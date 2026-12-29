// Agent orchestration stays in the extension; local execution uses MCP/WebSocket.
import { browserPlatform } from './runtime-platform.js';
import { store } from './storage.js';
import { LocalWorkspace } from './local-workspace.js';
import { LocalMcpClient } from './local-mcp.js';
import { loadSettings, DEFAULT_MAX_STEPS } from './settings.js';
import { BrowserExecutor } from './browser-executor.js';
import { ModelOutputTruncatedError, requestModel } from './model-client.js';
import { TOOL_DEFINITIONS } from './tool-definitions.js';
import { compileWithMemory, validateValue, actionKind } from './context-compiler.js';
import { memoryUpdater } from './working-memory.js';
import { previousExchanges, previousMemoryRun } from './conversation-history.js';
import { DEFAULT_OUTPUT_TOKENS, recordContextUsage } from './context-budget.js';
import { createPlan, updatePlan, planChanges } from './plan-store.js';
import { addUsage, emptyUsage, usageTotals } from './token-usage.js';
import { diffArtifacts } from './artifacts.js';
const observationTools=new Set(['snapshot','find_pattern','screenshot']);
const terminalTools=new Set(['finished','call_user']);
import {cleanUrl,omitSnapshotRef} from './snapshot.js';
const localTools=new Set(['create_plan','update_plan','command','review_file','search_skills','load_skills','save_as_pdf']);
export function needsAutoSnapshot(results,proposed=false) {
  for(let i=results.length-1;i>=0;i--) {
    const record=results[i];
    if(record.result?.executed===false)continue;
    if(terminalTools.has(record.name)||observationTools.has(record.name))return false;
    if(localTools.has(record.name))continue;
    if(record.name==='browser_code'&&!proposed&&!record.result?.metadata?.page_changed)continue;
    return true;
  }
  return false;
}
const MAX_SKILL_SEARCHES=3;
export function activeTools(step,available,ids,loaded,searches=0) {
  return TOOL_DEFINITIONS.filter(({function:{name}})=>{
    if(name==='search_skills')return available&&searches<MAX_SKILL_SEARCHES;
    if(name==='load_skills')return available&&step>1&&Boolean(ids?.some(id=>!loaded.has(id)));
    return true;
  });
}

function validateCall(call,tools,isLast) {
  const {name,arguments:raw}=call.function;
  if(terminalTools.has(name)&&!isLast)throw new Error('Terminal tool must be last');
  const schema=tools.find(t=>t.function.name===name)?.function.parameters;
  if(!schema)throw new Error(`Unsupported tool ${name}`);
  try {
    const args=JSON.parse(raw);
    validateValue(args,schema,schema.$defs||{});
    if(name==='search_skills'&&args.queries.some(query=>!query.trim()))throw new Error('Expected non-empty keywords');
    if(name==='browser_code'&&(!(args.code||args.script_path)||
      ['code','script_path'].some(k=>k in args&&!args[k].trim())))throw new Error('Expected code or script_path');
  } catch(error) { throw new Error(`${name}: ${error.message}`); }
}

// Retry generation within this step. Never replay earlier actions or commit partial calls.
async function requestAgentStep(settings,messages,tools,signal,onUsage,event,firstPlan) {
  const limit=3;
  let input=messages;
  for(let attempt=1;;attempt++) {
    signal.throwIfAborted();
    try {
      const result=await requestModel(settings,input,tools,signal,undefined,onUsage);
      if(firstPlan) {
        const calls=result.message.tool_calls||[];
        const searches=calls.filter(c=>c.function.name==='search_skills');
        const plans=calls.filter(c=>firstPlan.includes(c.function.name));
        try {
          if(searches.length!==1||plans.length!==1)throw new Error('Missing or duplicate plan/search call');
          for(const [i,call] of calls.entries())validateCall(call,tools,i===calls.length-1);
        } catch(error) {
          if(attempt>=limit) {
            // Keep only this attempt's ordinary calls. The normal batch validation
            // below still runs before any side effects or conversation replay.
            result.message.tool_calls=calls.filter(c=>!['search_skills','load_skills'].includes(c.function.name));
            return {...result,input,skipSkills:true};
          }
          await event('model.retry',{reason:'skill_search',attempt:attempt+1,limit});
          input=[...messages,{role:'user',content:
            `The previous batch was discarded (${error.message}). No tools ran. Return one search_skills call with 1–3 relevant keyword queries and one plan call (`+
            firstPlan.join(' or ')+') together in this response. Do not include URLs or private values in queries.'}];
          continue;
        }
      }
      return {...result,input};
    } catch(error) {
      signal.throwIfAborted();
      if(!(error instanceof ModelOutputTruncatedError))throw error;
      if(attempt>=limit) {
        const budget=settings.contextOutputTokens??DEFAULT_OUTPUT_TOKENS;
        throw new ModelOutputTruncatedError(`模型输出被截断，连续 ${limit} 次未能生成完整回复。本步未执行任何工具，之前的进度已保存。请在模型设置中检查输出预算（当前 ${budget} tokens）和模型服务端的长度限制。`);
      }
      await event('model.retry',{reason:'length',attempt:attempt+1,limit});
      const guidance=firstPlan?'Return only search_skills and one short plan call together.':attempt===1
        ? 'Keep the response short. Split long code or large outputs across multiple steps.'
        : 'Return only one small, complete tool call now. Write long files in small chunks across steps.';
      input=[...messages,{role:'user',content:
        'Your previous response hit the output limit and was discarded. No tools from that response ran. '+
        'Continue from the last confirmed result. Do not repeat completed actions. '+guidance}];
    }
  }
}

export class RuntimeClient {
  constructor(){this.listeners=new Set();this.active=null;}
  setBridge(bridge){
    this.removeBridgeListener?.();this.bridge=bridge;
    this.removeBridgeListener=bridge.onEvent((event,payload)=>{
      if(event==='disconnect' || (event==='cdp_event' && payload.method==='Venus.bridgeError')) {
        const active=this.active;
        if(!active || active.controller.signal.aborted)return;
        active.interruption=Object.assign(new Error(payload.reason||payload.params?.message||'浏览器控制已断开，任务已停止'),{code:'BROWSER_CONTROL_LOST'});
        active.controller.abort(active.interruption);
      }
    });
  }
  onEvent(fn){this.listeners.add(fn);return ()=>this.listeners.delete(fn);}
  emit(runId,event,payload){for(const fn of this.listeners)fn({runId,event,payload});}
  async request(method,params={}) {
    if(method==='hello')return {protocolVersion:4,runtime:'extension-local-mcp'};
    if(['artifact_inventory','artifact_status','open_artifact_folder'].includes(method)) {
      const client=new LocalMcpClient(params.settings||await loadSettings());
      try {return await client.workspace(params.conversationId,method==='open_artifact_folder'?'open_folder':method,
        {path:params.path,paths:params.paths,expectedWorkspace:params.workspacePath},10000);}
      finally {client.close();}
    }
    if(method==='workspace'||method==='test_local') {
      const client=new LocalMcpClient(params.settings||await loadSettings());
      try {return await client.workspace(params.conversationId||'connection-test','info');}
      finally {client.close();}
    }
    if(method==='test_model') {
      await requestModel(params,[{role:'user',content:'Reply OK.'}],[],AbortSignal.timeout(30000));return {ok:true};
    }
    if(method==='stop') {
      const active=this.active;
      if(active){active.controller.abort(new Error('Stopped by user'));await active.promise;}
      return {stopped:true};
    }
    if(method==='start') {
      if(this.active)throw new Error('已有任务正在运行');
      const active={controller:new AbortController(),runId:params.runId};this.active=active;
      active.promise=Promise.resolve().then(()=>this.run(params,active.controller.signal)).catch(error=>{
        const failure=active.interruption||error;
        this.emit(params.runId,active.controller.signal.aborted&&!active.interruption?'stopped':'error',{message:failure.message,code:failure.code});
      }).finally(()=>{if(this.active===active)this.active=null;});
      return {started:true};
    }
    throw new Error(`Unknown runtime request ${method}`);
  }
  async run(params,signal) {
    return navigator.locks.request('venus-harness-workspace',{ifAvailable:true},async lock=>{
      if(!lock)throw new Error('另一个插件窗口正在运行任务，请等待完成');
      return this.runLocked(params,signal);
    });
  }
  async runLocked(params,signal) {
    const {conversationId,runId,task,settings}=params;
    const maxSteps=settings.maxSteps||DEFAULT_MAX_STEPS;
    const trajectoryRun=settings.saveActionScreenshots === true ? crypto.randomUUID() : null;
    const local=new LocalMcpClient(settings,this.bridge,signal);
    let workspace;
    try {workspace=await new LocalWorkspace(conversationId,local).init();}
    catch(error){local.close();throw error;}
    const executor=new BrowserExecutor(this.bridge,workspace,signal,local);
    const state=await store.get(conversationId)||{step:0,events:[],turns:[],userTurns:[],plan:null};
    if(!state.totalUsage) {
      state.usageHistoryIncomplete=state.turns.length>0;
      state.totalUsage=emptyUsage();
    }
    state.usage=emptyUsage();
    state.artifacts=null;
    // A closed panel can leave a proposed call without a persisted result.
    for(const turn of state.turns)for(const call of turn.message.tool_calls||[])if(!turn.results.some(r=>r.id===call.id))turn.results.push({id:call.id,name:call.function.name,ok:false,result:{error:'Previous run interrupted; execution may have partially completed. Inspect before retrying.'}});
    const conversationHistory=previousExchanges(state);
    const sourceRunId=previousMemoryRun(state);
    Object.assign(state,{task,status:'running',runId,platform:browserPlatform(params.platform),maxSteps,runStep:0,workspaceLocation:workspace.location(),images:params.images||[],reviewImage:null,feedback:'',promptTokens:0,completionTokens:0});
    state.userTurns.push({task,runId,at:new Date().toISOString()});
    // Tool history, step counters and compaction boundaries belong to this run.
    const runTurns=[];
    // Only a successful plan tool binds the current run to a plan. Until then
    // the previous plan is available for explicit continuation via update_plan.
    let runPlan=null;
    let compaction,usageAnchor,memory,lastSnapshot=null,skillSearches=0;
    let skillsEnabled=workspace.info.skills;
    const skillIds=[];
    const loaded=new Map();
    const supportsHarness=workspace.info.harness>=2;
    const save=()=>store.put(conversationId,state);
    const event=async(type,payload)=>{
      if(type==='memory.updated')state.memoryRunId=runId;
      const e={event_type:type,step:state.step,payload,sequence:state.events.length+1,at:new Date().toISOString()};
      state.events.push(e);await save();this.emit(runId,'harness_event',e);
    };
    const onUsage=async(rawUsage,{requestedAt})=>{
          addUsage(state.usage,rawUsage,requestedAt);
          addUsage(state.totalUsage,rawUsage,requestedAt);
          const totals=usageTotals(state.usage);
          state.promptTokens=totals.input;state.completionTokens=totals.output;
          await event('model.usage',{usage:rawUsage,requested_at:requestedAt,run_usage:structuredClone(state.usage),
            total_usage:structuredClone(state.totalUsage),history_incomplete:state.usageHistoryIncomplete});
    };
    let artifactBaseline, artifactScanError, artifactsCollected=false;
    const collectArtifacts=async()=>{
      if(artifactsCollected)return;
      artifactsCollected=true;
      try {
        if(!artifactBaseline)throw new Error(artifactScanError||'未能记录任务开始时的文件列表');
        const after=await this.request('artifact_inventory',{conversationId,settings});
        state.artifacts=diffArtifacts(artifactBaseline,after);
      } catch(error) {
        state.artifacts={files:[],workspacePath:workspace.location().path,
          warning:`无法完整检查本次产物，请确认本地服务已更新并运行：${error.message}`};
      }
      await event('artifacts.collected',structuredClone(state.artifacts));
    };
    try {
      if(!supportsHarness)throw new Error('本地 MCP 版本过旧，请重新运行安装脚本并重启服务，再重新加载插件。');
      if(settings.workingMemory!==false && sourceRunId && sourceRunId!==runId && workspace.info.memoryInheritance) {
        memory=await local.workspace(conversationId,'memory_inherit',{
          runId,sourceRunId,budget:settings.workingMemoryTokens??8192});
      }
      try {artifactBaseline=await this.request('artifact_inventory',{conversationId,settings});}
      catch(error){artifactScanError=error.message;}
      await event('usage.restored',{run_usage:structuredClone(state.usage),total_usage:structuredClone(state.totalUsage),history_incomplete:state.usageHistoryIncomplete});
      if(state.plan)await workspace.write('plan.json',JSON.stringify(state.plan,null,2),true,signal);
      state.observation=await executor.start(params.targetId);
      state.observation=await executor.observation('screenshot');
      if(!state.initialObservation)state.initialObservation=state.observation;
      await event('observation.captured',state.observation);
      for(let round=0;round<maxSteps;round++) {
        signal.throwIfAborted();state.step++;state.runStep=round+1;state.tabs=await executor.tabs();state.downloads=await executor.downloads();
        const knownDownloadFailures=new Set(state.downloads.filter(d=>d.status==='failed').map(d=>d.id));
        const pending=await executor.pendingDialogs();
        const feedback=[state.feedback,pending?.text].filter(Boolean).join('\n');
        const tools=activeTools(state.runStep,skillsEnabled,skillIds,loaded,skillSearches);
        const workspaceFiles=await local.workspace(conversationId,'observe_files',{runId,step:state.runStep});
        const modelState={...state,plan:runPlan,feedback,memory,conversationHistory,workspaceFiles,loadedSkills:[...loaded.values()],step:state.runStep,turns:runTurns,events:[],contextCompaction:compaction,contextUsageAnchor:usageAnchor};
        const update=settings.workingMemory!==false
          ?memoryUpdater(modelState,settings,workspace,signal,onUsage,event):null;
        const messages=await compileWithMemory(modelState,settings,tools,update);
        memory=modelState.memory;
        const previousCutoff=JSON.stringify(compaction);
        compaction=modelState.contextCompaction;
        state.contextManifest=modelState.contextManifest;
        state.contextCompaction=compaction;
        if((compaction.cutoff || compaction.planStep || compaction.summaryCutoff) && previousCutoff!==JSON.stringify(compaction))
          await event('context.compacted',state.contextManifest);
        await event('context.compiled',{message_count:messages.length,...state.contextManifest});
        const firstPlan=skillsEnabled&&state.runStep===1
          ? (state.plan?['create_plan','update_plan']:['create_plan']) : null;
        const {message,usage,input,skipSkills}=await requestAgentStep(settings,messages,tools,signal,onUsage,event,firstPlan);
        if(skipSkills)skillsEnabled=false;
        recordContextUsage(input,modelState,usage,tools);
        usageAnchor=modelState.contextUsageAnchor;
        // Normalize provider IDs before saving so even rejected batches remain valid
        // assistant/tool pairs when replayed to another OpenAI-compatible provider.
        const calls=[];
        for(const call of message.tool_calls||[]) {
          const name=call.function.name;
          if(observationTools.has(name)&&calls.at(-1)?.function.name===name)calls.pop();
          if(name==='snapshot'||name==='launch') {
            try {
              const args=JSON.parse(call.function.arguments);
              if(name==='snapshot'&&omitSnapshotRef(args?.ref)) {
                delete args.ref;call.function.arguments=JSON.stringify(args);
              } else if(name==='launch'&&typeof args?.url==='string'&&cleanUrl(args.url)!==args.url) {
                args.url=cleanUrl(args.url);call.function.arguments=JSON.stringify(args);
              }
            } catch {} // Batch validation reports malformed arguments.
          }
          calls.push(call);
        }
        const seen=new Set();
        for(const [index,call] of calls.entries()) {
          if(!call.id||seen.has(call.id)) {
            call.id=`venus_${state.step}_${index}`;
            while(seen.has(call.id))call.id+='_';
          }
          seen.add(call.id);
        }
        if(calls.length)message.tool_calls=calls;
        let defaultObservationId=null;
        await event('model.response',{content:message.content,tool_calls:[...calls],prompt_tokens:usage.prompt_tokens||0,completion_tokens:usage.completion_tokens||0});
        const page=state.tabs.find(tab=>tab.active);
        const turn={step:state.step,message,results:[],context:modelState.contextInput,runId,
          page:{page_id:page?.page_id||executor.targetId,title:page?.title||'',tabs:state.tabs}};
        state.turns.push(turn);runTurns.push({...turn,step:state.runStep});
        let invalidBatch='',batchFailed=false;
        try {
          if(!calls.length)throw new Error('Use native tools; finish with finished or call_user');
          const ids=new Set();
          for(const [i,call] of calls.entries()) {
            if(!call.id || ids.has(call.id))throw new Error('Missing or duplicate tool call ID');ids.add(call.id);
            validateCall(call,tools,i===calls.length-1);
          }
        }catch(e){invalidBatch=e.message;await executor.releaseDrag();}
        state.feedback=invalidBatch?'The previous model response did not contain a valid action or sequential action batch.':'';
        executor.largeReadTokens=calls.length===1&&calls[0].function.name==='review_file'&&usageAnchor?.step===state.runStep
          ?Math.max(0,(state.contextManifest.context_threshold_tokens||0)-usageAnchor.prompt_tokens-usageAnchor.completion_tokens-4096):0;
        const count=calls.length;
        for(let index=0;index<=count;index++) {
          signal.throwIfAborted();
          let prepared,prepareError;
          if(index===count) {
            if(invalidBatch||settings.autoSnapshot===false||
               !needsAutoSnapshot(calls.map(c=>c.function),true)||
               !needsAutoSnapshot(turn.results))break;
            try {
              prepared=await executor.tool('snapshot',{});
              if(prepared.text===lastSnapshot)break;
              lastSnapshot=prepared.text;
            }catch(error){signal.throwIfAborted();lastSnapshot=null;prepareError=error;}
            const base=`auto_snapshot_${String(runId||'run').slice(0,8)}_${state.runStep}`;
            defaultObservationId=base;let suffix=0;
            while(seen.has(defaultObservationId))defaultObservationId=`${base}_${++suffix}`;
            calls.push({id:defaultObservationId,type:'function',function:{name:'snapshot',arguments:'{}'}});
          }
          const call=calls[index],name=call.function.name,kind=actionKind(name);let args;
          try{args=JSON.parse(call.function.arguments);}catch{args={};}
          const trailingObservation=index===calls.length-1 && observationTools.has(name);
          const skipped=!invalidBatch && batchFailed && !trailingObservation && !(firstPlan&&name==='search_skills');
          await event('action.proposed',{kind,args,call_index:index,tool_call_id:call.id,runtime_default_observation:call.id===defaultObservationId,
            ...(skipped?{skipped:true}:{})});
          let result,ok=false,trajectory;
          if(invalidBatch) {
            result={status:'error',executed:false,error:invalidBatch};
          } else if(skipped) {
            if(name==='drag')await executor.releaseDrag();
            result={status:'skipped',executed:false,error:'Skipped because an earlier tool call in the same sequential batch failed or was interrupted by a dialog.'};
          } else try {
            if(trajectoryRun) {
              try {
                const capture=await executor.observation('screenshot');
                signal.throwIfAborted();
                const match=/^data:image\/(jpeg|png);base64,([\s\S]+)$/.exec(capture.image||'');
                if(!match)throw new Error('Screenshot returned no supported image');
                const path=`trajectory/step-${String(state.step).padStart(4,'0')}-action-${String(index+1).padStart(2,'0')}-before-${trajectoryRun}.${match[1]==='jpeg'?'jpg':'png'}`;
                await workspace.write(path,Uint8Array.from(atob(match[2]),c=>c.charCodeAt(0)),false,signal);
                trajectory={before_screenshot:path};
              } catch(error) {
                signal.throwIfAborted();
                trajectory={error:`执行前截图保存失败：${error.message}`};
              }
            }
            signal.throwIfAborted();
            if(name==='search_skills'||name==='load_skills') {
              if(name==='search_skills') {
                if(skillSearches>=MAX_SKILL_SEARCHES)throw new Error('Skill search limit reached');
                skillSearches++;
              }
              result=await local.workspace(conversationId,name,{runId,step:state.runStep,...args});
              if(name==='search_skills')skillIds.push(...result.products[0].value.flatMap(group=>group.matches.map(match=>match.id)));
              else for(const manifest of result.metadata.site_skills)loaded.set(manifest.site+'/'+manifest.selected[0],manifest);
            } else if(name==='create_plan'||name==='update_plan') {
              const before=name==='create_plan'?runPlan:state.plan;
              const plan=name==='create_plan'?createPlan(args,before):updatePlan(before,args.operations,args.experience);
              if(!before && state.plan) {
                await workspace.write(`.tmp/plans/before-step-${state.step}.json`,JSON.stringify(state.plan,null,2),true,signal);
              }
              await workspace.write('plan.json',JSON.stringify(plan,null,2),true,signal);
              result={status:'success',changes:planChanges(before,plan)};
              runPlan=state.plan=plan;
            } else if(name==='finished'||name==='call_user') {
              await executor.releaseDrag();
              const downloads=await executor.downloads();
              const failed=downloads.find(d=>d.status==='failed'&&!knownDownloadFailures.has(d.id));
              if(failed)throw new Error(`A new download failed: ${failed.error||failed.filename||failed.id}`);
              state.downloads=downloads;
              result={status:'success',content:args.content};state.status=name==='finished'?'completed':'waiting_user';state.finalAnswer=args.content;
            } else {
              if(prepareError)throw prepareError;
              const value=prepared??await executor.tool(name,args);
              result=value && typeof value==='object'?value:{value:value??null};
              if(name==='snapshot'&&args.ref&&result.metadata?.snapshot_ref===null) {
                // The journal shares the proposed args and call with the saved model turn.
                delete args.ref;
                call.function.arguments='{}';
              }
              if(['snapshot','screenshot','find_pattern'].includes(name)) {
                state.observation=result;await event('observation.captured',result);
              }
              if(name==='review_file' && result.image)state.reviewImage=result.image;
            }
            const downloads=await executor.downloads();
            const fresh=downloads.filter(d=>!state.downloads?.some(old=>old.id===d.id&&old.status===d.status));
            state.downloads=downloads;if(fresh.length)result={...result,downloads:fresh};
            signal.throwIfAborted();ok=true;
          }catch(e){
            result={...(e.metadata?{metadata:e.metadata}:{}),error:signal.aborted?'Interrupted during execution; earlier effects may have completed. Inspect before retrying.':e.message};
            if(!['update_plan','snapshot','search_skills','load_skills'].includes(name))batchFailed=true;
          }
          if(call.id===defaultObservationId)result.metadata={...result.metadata,auto_snapshot:true};
          if(trajectory)result={...result,trajectory};
          const {image,...stored}=result;
          turn.results.push({id:call.id,name,ok,result:stored,...(invalidBatch?{invalidBatch:true}:{}),...(image?{image}:{}),
            page:{page_id:executor.targetId||'',url:result.url||state.observation?.url||''}});
          await event(ok?'action.completed':stored.status==='skipped'?'action.skipped':'action.failed',{action_kind:kind,action_args:args,call_index:index,tool_call_id:call.id,runtime_default_observation:call.id===defaultObservationId,ok,execution_result:stored,final_answer:args.content});
          signal.throwIfAborted();
        }
        if(['completed','waiting_user'].includes(state.status)) {
          await collectArtifacts();
          signal.throwIfAborted();
          await save();this.emit(runId,'result',{status:state.status,final_result_response:state.finalAnswer,total_prompt_tokens:state.promptTokens,total_completion_tokens:state.completionTokens,
            usage:state.usage,total_usage:state.totalUsage,history_incomplete:state.usageHistoryIncomplete,artifacts:state.artifacts});return;
        }
        await save();
      }
      throw new Error(`已达到最大步数 ${maxSteps}；历史已保存，可以继续任务`);
    }catch(e){
      state.status=signal.aborted?'stopped':'failed';state.error=e.message;
      await executor.releaseDrag();
      await collectArtifacts();
      for(const turn of state.turns)for(const call of turn.message.tool_calls||[])if(!turn.results.some(r=>r.id===call.id))turn.results.push({id:call.id,name:call.function.name,ok:false,result:{error:'Not executed: run interrupted before this call started'}});
      await save();throw e;
    }
    finally{await executor.dispose();local.close();}
  }
}
export const runtime=new RuntimeClient();
