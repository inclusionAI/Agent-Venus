import {store} from './storage.js';
import {loadSettings} from './settings.js';
import {requestModel} from './model-client.js';
import {LocalMcpClient} from './local-mcp.js';
import {actionKind} from './context-compiler.js';
import {nativeToolReply} from './context-messages.js';
import {emptyUsage,addUsage,usageTotals} from './token-usage.js';

// Only review the prefix ending at the clicked answer. Keep historical browser
// excerpts separate from this run's plan replay, files and terminal status.
function excerpt(text,limit) {
  const raw=String(text??'').replace(/<think>[\s\S]*?<\/think>/gi,'').trim();
  const half=Math.floor((limit-5)/2);
  return raw.length<=limit?raw:raw.slice(0,half)+' […] '+raw.slice(-half);
}

function reviewHistory(state,runId,turns) {
  const users=state.userTurns||[],end=users.findIndex(t=>t.runId===runId);
  if(end<0)return [];
  const groups=new Map(users.slice(Math.max(0,end-24),end).map(t=>[t.runId,[]]));
  for(const turn of state.turns)groups.get(turn.runId)?.push(turn);
  const titles=new Set(turns.map(t=>t.page?.title).filter(Boolean));
  const history=[];
  let remaining=16000,actionBudget=10000;
  for(let i=end-1;i>=Math.max(0,end-24)&&remaining>0;i--) {
    const prior=users[i],actions=[];
    let answer='';
    for(const turn of groups.get(prior.runId)) {
      for(const record of turn.results) {
        if(record.ok&&['finished','call_user'].includes(record.name)) {
          answer=excerpt(record.result?.content,1000);
          continue;
        }
        if(!actionBudget||!['browser_code','drag','click','double_click','long_press','hotkey','scroll'].includes(record.name))continue;
        if(i!==end-1&&!titles.has(turn.page?.title))continue;
        const call=turn.message.tool_calls?.find(c=>c.id===record.id);
        if(!call||record.result?.status==='skipped')continue;
        const result=record.ok?record.result?.value:record.result?.error;
        actions.push({event_type:record.ok?'action.completed':'action.failed',payload:{
          action_kind:actionKind(record.name),title:excerpt(turn.page?.title,140),
          args_excerpt:excerpt(call.function.arguments,520),
          result_excerpt:excerpt(typeof result==='string'?result:JSON.stringify(result),360)}});
      }
    }
    const events=[{event_type:'user.input',payload:{content:excerpt(prior.task,1600)}}];
    if(answer)events.push({event_type:'assistant.answer',payload:{content:answer}});
    const cost=JSON.stringify(events).length;
    if(cost>remaining)break;
    remaining-=cost;
    for(const action of actions.slice(-8).reverse()) {
      const size=JSON.stringify(action).length;
      if(size>actionBudget)break;
      actionBudget-=size;
      events.splice(1,0,action);
    }
    history.unshift(...events.map(e=>({...e,run_id:prior.runId})));
  }
  if(users[end].task)history.push({event_type:'user.input',payload:{content:users[end].task},run_id:runId});
  return history.map((event,i)=>({...event,seq:i+1,step:0,review_context:true}));
}

export function reviewData(state,conversationId,runId) {
  const turns=state.turns.filter(turn=>turn.runId===runId);
  if(!turns.length)throw new Error('未找到本次任务的执行记录');
  const events=reviewHistory(state,runId,turns);
  let finalAnswer='',status='failed';
  for(const [i,turn] of turns.entries()) {
    const emit=(event_type,payload)=>events.push({event_type,payload,seq:events.length+1,run_id:runId,step:i+1});
    const calls=(turn.message.tool_calls||[]).filter(c=>!['snapshot','search_skills','load_skills'].includes(c.function.name));
    emit('observation.captured',turn.page||{});
    emit('model.response',{content:(turn.message.content||'').replace(/^\s*<think>[\s\S]*?<\/think>\s*/,''),
      tool_calls:calls});
    for(const call of calls) {
      const record=turn.results.find(r=>r.id===call.id);
      if(!record)continue;
      const name=call.function.name;
      let args={};
      try{args=JSON.parse(call.function.arguments);}catch{}
      const reply=nativeToolReply(call,record).content;
      if(record.ok&&name==='finished'){status='completed';finalAnswer=args.content;}
      emit(record.ok?'action.completed':'action.failed',{action_kind:actionKind(name),action_args:args,
        tool_call_id:call.id,ok:record.ok,page_id:record.page?.page_id,
        execution_result:{status:reply.status,...reply.result}});
    }
  }
  return {events,state:{run_id:runId,task_id:conversationId,step:turns.length,status,final_answer:finalAnswer,
    goal:state.userTurns?.find(t=>t.runId===runId)?.task||''}};
}

function usageText(usage) {
  const t=usageTotals(usage);
  if(!t.requests)return '';
  if(t.requests===t.missingInput&&t.requests===t.missingOutput)return ' · 模型未提供用量';
  return ` · 输入 ${t.input}，输出 ${t.output} token${t.missingInput||t.missingOutput?'（部分）':''}`;
}

export async function learnRun(conversationId,runId,notify,{restart=false}={}) {
  return navigator.locks.request('venus-harness-workspace',{ifAvailable:true},async lock=>{
    if(!lock)throw new Error('请等待当前任务或复盘结束');
    const state=await store.get(conversationId);
    if(!state)throw new Error('本地执行记录已清除');
    const reviews=state.skillReviews??={};
    const previous=reviews[runId];
    if(previous?.complete&&!restart)return previous;
    const attempt=restart?crypto.randomUUID():previous?.attempt;
    const data=reviewData(state,conversationId,runId);
    const settings=await loadSettings(),client=new LocalMcpClient(settings);
    const usage=restart?emptyUsage():previous?.usage||emptyUsage();
    let count=0;
    try {
      client.reviewModel=async({messages,maxTokens})=>{
        notify(`模型复盘中 · 第 ${++count} 次请求`);
        const result=await requestModel({...settings,contextOutputTokens:maxTokens},messages,[],undefined,undefined,
          async(raw,{requestedAt})=>{
            addUsage(usage,raw,requestedAt);
            addUsage(state.totalUsage??=emptyUsage(),raw,requestedAt);
          });
        return {content:result.message.content,tool_calls:result.message.tool_calls,usage:result.usage};
      };
      const report=await client.workspace(conversationId,'learn_skills',{...data,model:settings.model,attempt},3600000);
      reviews[runId]={text:reviewText(report)+usageText(usage),usage,attempt,complete:report.status==='complete',
        path:report.path,details:report.details};
    } catch(error) {
      reviews[runId]={text:'复盘失败 · '+error.message+usageText(usage),usage,attempt,complete:false};
    } finally {client.close();}
    await store.put(conversationId,state);
    return reviews[runId];
  });
}

export function reviewText(report) {
  const updated=Object.keys(report.sites).filter(site=>report.sites[site]==='updated');
  const applied=Object.keys(report.sites).filter(site=>report.sites[site]==='already_applied');
  let text=updated.length?'已写入技能库 · '+updated.join('、'):
    applied.length?'已处理过 · '+applied.join('、'):
    report.pending?'复盘未完成':!report.experiences?'未找到可复盘的记录，未调用模型':
    report.audited?'合并后技能库无变化':report.drafted?'候选经验未通过证据审核':'未提取到可入库的经验';
  if(report.unverified)text+=` · ${report.unverified} 条教学待验证`;
  if(report.pending)text+=` · ${report.pending} 段待重试`;
  return text;
}

export function renderSkillReview(parent,conversationId,runId) {
  const section=document.createElement('div'),button=document.createElement('button'),note=document.createElement('span');
  section.className='skill-review';button.type='button';button.textContent='学习到技能库';
  const hint='复盘会向当前模型发送截至本轮的对话和相关操作摘录，可能产生额外费用。';
  note.textContent=hint;
  button.title=hint;
  const details=document.createElement('details'),summary=document.createElement('summary'),body=document.createElement('div');
  summary.textContent='复盘详情';
  details.append(summary,body);details.hidden=true;
  section.append(button,note,details);parent.append(section);
  function show(result) {
    note.textContent=result.text;
    note.title=result.path||'';
    body.textContent=(result.details||[]).join('\n');
    details.hidden=!body.textContent;
    restart=Boolean(result.complete);
    button.disabled=false;
    button.textContent=restart?'重新复盘':'重试复盘';
  }
  let started=false,restart=false;
  store.get(conversationId).then(state=>{
    const result=state?.skillReviews?.[runId];
    if(result&&!started)show(result);
  }).catch(()=>{});
  button.addEventListener('click',async()=>{
    started=true;button.disabled=true;button.textContent='复盘中…';
    details.hidden=true;
    note.textContent='正在整理本次任务的执行记录…';
    try{show(await learnRun(conversationId,runId,text=>{note.textContent=text;},{restart}));}
    catch(error){show({text:error.message,complete:restart});}
  });
}
