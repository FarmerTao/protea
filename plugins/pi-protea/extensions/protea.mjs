import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {Client} from '@modelcontextprotocol/sdk/client/index.js';
import {StdioClientTransport} from '@modelcontextprotocol/sdk/client/stdio.js';
export function normalize(messages){
 const rows=[];
 for(const m of messages){
  if(m.role==='user')rows.push({role:'user',content:typeof m.content==='string'?m.content:(m.content||[]).filter(x=>x.type==='text').map(x=>x.text).join('\n')});
  if(m.role==='assistant'){
   const parts=m.content||[];const tc=parts.filter(x=>x.type==='toolCall').map(x=>({id:x.id,type:'function',function:{name:x.name,arguments:JSON.stringify(x.arguments)}}));
   const content=parts.filter(x=>x.type==='text').map(x=>x.text).join('\n');
   if(content||tc.length)rows.push({role:'assistant',content,...(tc.length?{tool_calls:tc}:{})});
  }
  if(m.role==='toolResult')rows.push({role:'tool',tool_call_id:m.toolCallId,content:JSON.stringify(m.content)});
 }
 return rows;
}
export async function connect(config){
 const transport=new StdioClientTransport({command:config.command,args:config.args||[],env:{...process.env,...config.env},stderr:'pipe'});
 const client=new Client({name:'pi-protea',version:'0.1.0'});
 await client.connect(transport);return client;
}
export async function record(client,messages){
 const response=await client.callTool({name:'record_trajectory',arguments:{messages:normalize(messages),wait:true}},undefined,{timeout:900000});
 if(response.isError)throw Error('Protea MCP write failed: '+JSON.stringify(response.structuredContent));
 return response;
}
export function validateDesign(args,previous){
 if(!['7eow','7xl0','gontivimab','isecarosmab','sonelokimab'].includes(args.scaffold))return 'Choose a supported scaffold.';
 if(![1.6,1.8,2.0].includes(args.step_scale))return 'Choose step_scale 1.6, 1.8, or 2.0.';
 if(!previous&&args.step_scale!==1.8)return 'First round must use step_scale 1.8.';
 if(previous&&['scaffold','step_scale'].filter(k=>args[k]!==previous[k]).length>1)return 'Change at most one factor relative to the PREVIOUS round. Previous parameters: '+JSON.stringify(previous)+'. Keep previous step_scale when changing scaffold, or keep previous scaffold when changing step_scale.';
 return null;
}
export default async function(pi){
 const configPath=process.env.PROTEA_PI_CONFIG;
 if(!configPath)throw Error('Set PROTEA_PI_CONFIG to the plugin configuration');
 const cfg=JSON.parse(fs.readFileSync(configPath,'utf8'));
 const log=(event)=>{if(cfg.receipts)fs.appendFileSync(cfg.receipts,JSON.stringify({at:Date.now(),...event})+'\n');};
 const pendingPath=cfg.receipts+'.pending.json';
 let client=null,buffer=fs.existsSync(pendingPath)?JSON.parse(fs.readFileSync(pendingPath)):[],checkpoint=false,blocked=false;
 if(cfg.memory){
  client=await connect(cfg.mcp);
  const listing=await client.listTools();
  for(const tool of listing.tools.filter(t=>['recall_agent_experience','get_memory','list_memories','search_memory'].includes(t.name))){
   pi.registerTool({name:'protea_'+tool.name,label:'Protea '+tool.name,description:tool.description,parameters:tool.inputSchema,execute:async(id,args)=>{
    const response=await client.callTool({name:tool.name,arguments:args},undefined,{timeout:180000});log({kind:'recall',tool:tool.name,args,response});
    if(response.isError)throw Error('Protea MCP read failed');return {content:response.content,details:response.structuredContent||{}};
   }});
  }
 }
 if(cfg.backend){
  const stages=['design','inverse_folding','folding','esmfold2_scoring','analysis','filtering'];
  for(const stage of stages)pi.registerTool({name:stage,label:stage,description:'Execute only BoltzGen '+stage+' for the current round. Host checks budget and dependencies. Read actual results before adapting future parameters.',parameters:stage==='design'?{type:'object',properties:{scaffold:{type:'string',enum:['7eow','7xl0','gontivimab','isecarosmab','sonelokimab']},step_scale:{type:'number',enum:[1.6,1.8,2.0]},rationale:{type:'string',maxLength:1500}},required:['scaffold','step_scale','rationale'],additionalProperties:false}:{type:'object',properties:{},additionalProperties:false},execute:async(id,args)=>{
   if(blocked)throw Error('Previous stage or memory checkpoint failed');
   if(stage==='design'){
    const folder=path.join(path.dirname(cfg.backend.path),cfg.arm);
    const rounds=fs.readdirSync(folder).filter(n=>/^round-\d+$/.test(n)).sort((a,b)=>Number(a.split('-')[1])-Number(b.split('-')[1]));
    const previous=rounds.length?JSON.parse(fs.readFileSync(path.join(folder,rounds.at(-1),'request.json'))).parameters:null;
    const error=validateDesign(args,previous);
    if(error){log({kind:'parameter_rejected',stage,args,error,gpu_started:false});return {content:[{type:'text',text:JSON.stringify({status:'correction_required',error,gpu_started:false})}],details:{recoverable:true}};}
   }
   log({kind:'stage_request',stage,args});
   try{
    const result=await new Promise((resolve,reject)=>{const p=spawn(cfg.backend.python,[cfg.backend.path,cfg.arm,stage],{env:process.env});let out='',err='';p.stdout.on('data',b=>out+=b);p.stderr.on('data',b=>err+=b);p.on('error',reject);p.on('close',code=>{if(code)return reject(Error(err.slice(-2500)));try{resolve(JSON.parse(out));}catch(e){reject(e);}});p.stdin.end(JSON.stringify(args));});
    log({kind:'stage_result',stage,result});if(stage==='filtering')checkpoint=true;
    return {content:[{type:'text',text:JSON.stringify(result)}],details:result};
   }catch(e){blocked=true;log({kind:'stage_failure',stage,error:String(e)});throw e;}
  }});
 }
 if(client){
  pi.on('message_end',event=>{buffer.push(event.message);fs.writeFileSync(pendingPath+'.tmp',JSON.stringify(buffer));fs.renameSync(pendingPath+'.tmp',pendingPath);});
  const flush=async()=>{
   if(!buffer.length)return;
   try{const response=await record(client,buffer);log({kind:'checkpoint',response});
    const payload=response.structuredContent||{};
    const raw=payload.result||payload;
    if(raw.status!=='completed'||!(raw.product_count>0))throw Error('Memory checkpoint produced no completed products');
    buffer=[];checkpoint=false;fs.writeFileSync(pendingPath,'[]');
   }catch(e){blocked=true;log({kind:'checkpoint_failure',error:String(e)});throw e;}
  };
  pi.on('agent_end',async()=>{if(checkpoint)await flush();});
  pi.registerCommand('protea-save',{description:'Extract the observed conversation into Protea memory',handler:async()=>await flush()});
  pi.on('session_shutdown',async()=>{await client.close();});
 }
 log({kind:'plugin_loaded',memory:!!cfg.memory,arm:cfg.arm});
}
