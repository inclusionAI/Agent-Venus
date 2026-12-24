// Follow appended output and late image/layout growth without taking over history reading.
export function createConversationScroller(container, content) {
  let following=true,frame=null,lastTop=container.scrollTop;
  const nearBottom=()=>container.scrollHeight-container.clientHeight-container.scrollTop<=48;
  function schedule() {
    if(!following || frame!==null)return;
    frame=requestAnimationFrame(()=>{
      frame=null;if(!following)return;
      container.scrollTop=container.scrollHeight;
      lastTop=container.scrollTop;
    });
  }
  function onScroll() {
    const top=container.scrollTop;
    // A viewport resize can clamp scrollTop while keeping us at the bottom.
    if(top<lastTop-1){if(!nearBottom())following=false;}
    else if(nearBottom()){following=true;schedule();}
    lastTop=top;
  }
  function onWheel(event) {if(event.deltaY<0)following=false;}
  container.addEventListener('scroll',onScroll,{passive:true});
  container.addEventListener('wheel',onWheel,{passive:true});
  const mutation=new MutationObserver(schedule);
  mutation.observe(content,{childList:true,subtree:true,characterData:true,attributes:true});
  const resize=new ResizeObserver(schedule);
  resize.observe(container);resize.observe(content);
  return {
    schedule,
    reset(){following=true;lastTop=container.scrollTop;schedule();},
    dispose(){
      if(frame!==null)cancelAnimationFrame(frame);
      mutation.disconnect();resize.disconnect();
      container.removeEventListener('scroll',onScroll);container.removeEventListener('wheel',onWheel);
    },
  };
}
