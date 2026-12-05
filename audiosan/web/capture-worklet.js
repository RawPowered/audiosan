/* Lossless mono PCM capture, no monitor output. Transfer short bounded chunks. */
class AudiosanCapture extends AudioWorkletProcessor {
  constructor(){super();this.buf=new Int16Array(4096);this.pos=0;this.frames=0;this.active=true;this.max=Math.floor(sampleRate*300);this.port.onmessage=e=>{if(e.data==='stop'){this.active=false;this.flush();this.port.postMessage({type:'stopped'})}}}
  flush(){if(!this.pos)return;const chunk=this.buf.slice(0,this.pos);this.port.postMessage({type:'pcm',buffer:chunk.buffer},[chunk.buffer]);this.pos=0}
  process(inputs,outputs){for(const channel of (outputs[0]||[]))channel.fill(0);if(!this.active)return true;const input=inputs[0]?.[0];if(!input)return true;for(let i=0;i<input.length&&this.frames<this.max;i++){let v=Math.max(-1,Math.min(1,input[i]));this.buf[this.pos++]=Math.round(v*(v<0?32768:32767));this.frames++;if(this.pos===this.buf.length)this.flush()}if(this.frames>=this.max){this.active=false;this.flush();this.port.postMessage({type:'limit'})}return true}
}
registerProcessor('audiosan-capture',AudiosanCapture);
