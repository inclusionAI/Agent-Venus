import {estimateRequestTokens} from './context-budget.js';

const HISTORY_TOKENS=8192;
const emptyCost=estimateRequestTokens([]);

// Use only user text and successful terminal results from this conversation.
// Do not copy saved actor messages, action arguments, images or UI statistics.
export function previousExchanges(state) {
  const answers=new Map();
  for(const turn of state.turns) {
    if(!turn.runId)continue;
    for(const record of turn.results) {
      if(record.ok && ['finished','call_user'].includes(record.name) && record.result?.content) {
        answers.set(turn.runId,record.result.content);
      }
    }
  }
  const pairs=[];
  let remaining=HISTORY_TOKENS;
  for(let i=state.userTurns.length-1;i>=0 && remaining>0;i--) {
    const {task,runId}=state.userTurns[i];
    if(!task)continue;
    const answer=answers.get(runId);
    const pair=[{role:'user',content:answer?task:'[Earlier request without a final reply]\n'+task}];
    if(answer)pair.push({role:'assistant',content:answer});
    const cost=estimateRequestTokens(pair)-emptyCost;
    if(cost>remaining) {
      if(!pairs.length)return shorten(pair,remaining);
      break;
    }
    pairs.push(pair);
    remaining-=cost;
  }
  return pairs.reverse().flat();
}

// Keep both ends of a very long exchange, including closing file references.
function shorten(pair,budget) {
  const chars=pair.map(message=>Array.from(message.content));
  let lo=0,hi=budget*3,best=[];
  while(lo<=hi) {
    const n=Math.floor((lo+hi)/2);
    const candidate=pair.map(({role,content},i)=>({role,content:chars[i].length<=2*n?content:
      chars[i].slice(0,n).join('')+' …[excerpt]… '+chars[i].slice(chars[i].length-n).join('')}));
    if(estimateRequestTokens(candidate)-emptyCost<=budget){best=candidate;lo=n+1;}
    else hi=n-1;
  }
  return best;
}

// Before the first cross-run update, older stores only have step-indexed events.
export function previousMemoryRun(state) {
  if(state.memoryRunId)return state.memoryRunId;
  const last=state.events.findLast(e=>e.event_type==='memory.updated');
  if(!last)return null;
  return state.turns.findLast(turn=>turn.step<=last.step)?.runId||state.runId;
}
