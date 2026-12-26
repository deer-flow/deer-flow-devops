import { test } from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync, verify } from "node:crypto";
import * as worker from "./worker.mjs";

const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const env = {
  GITHUB_APP_PRIVATE_KEY: privateKey.export({ type: "pkcs8", format: "pem" }),
  GITHUB_APP_CLIENT_ID: "test-client",
  GITHUB_INSTALLATION_ID: "123"
};
const slot = Date.parse("2026-12-23T13:40:00Z");
const clock = slot + 50_000;
const old = {id: 1, status: "completed", conclusion: "success", created_at: new Date(slot - 600_000).toISOString()};
const recent = {...old, id: 2, created_at: new Date(slot + 1000).toISOString()};
const due = (runs) => worker.decide(runs, slot, clock);

test("JWT uses a valid RS256 signature and bounded lifetime", async () => {
  const [h,p,s] = (await worker.appJwt(env, 123456)).split(".");
  const claims = JSON.parse(Buffer.from(p, "base64url"));
  assert.equal(claims.iss, "test-client");
  assert.equal(claims.iat, 123396);
  assert.equal(claims.exp, 123996);
  assert.equal(verify("RSA-SHA256", Buffer.from(h+"."+p), publicKey, Buffer.from(s,"base64url")), true);
});
test("older completed run is due; newer completed run is skipped", () => {
  assert.equal(due([old]), "due");
  assert.equal(due([recent, old]), "already-triggered");
  assert.equal(due([{...old, conclusion:"failure"}]), "due");
});
test("queued, in-progress, waiting and unknown status fail closed", () => {
  for (const status of ["queued","in_progress","waiting","pending","requested","future-status"]) {
    assert.equal(due([recent,{...old,status}]), "in-flight");
  }
});
test("empty history is due, malformed data and stale event fail closed", () => {
  assert.equal(due([]), "due");
  assert.throws(()=>due(null), /invalid/i);
  assert.throws(()=>due([{...old, created_at:"not-a-date"}]), /invalid/i);
  assert.equal(worker.decide([old], slot, slot + 600_000), "stale-event");
  assert.equal(worker.decide([old], slot, slot - 1), "stale-event");
});
function fake(runs, {status=200, permission, dispatchResponse={workflow_run_id:42}, getStatus=200}={}) {
  const calls=[];
  const f=async(url,req)=>{
    const method=req.method??"GET";
    calls.push({url,method,body:req.body});
    if(url.endsWith("/access_tokens")) {
      const requested=JSON.parse(req.body);
      return Response.json({token:"secret-test-token",permissions:{actions:permission??requested.permissions.actions}});
    }
    if(url.includes("/runs?")) return Response.json({workflow_runs:runs},{status:getStatus});
    if(url.endsWith("/dispatches")) return status===204?new Response(null,{status}):Response.json(dispatchResponse,{status});
    if(url.endsWith("/installation/token")) return new Response(null,{status:204});
    throw Error("unexpected request");
  };
  return {f,calls};
}
test("dry run requests only read and never dispatches", async()=>{
  const {f,calls}=fake([old]);
  const [out]=await worker.schedule(env,slot,f,clock);
  assert.equal(out.action,"would-dispatch");
  assert.deepEqual(calls.map(c=>c.method),["POST","GET","DELETE"]);
  assert.deepEqual(JSON.parse(calls[0].body),{repositories:["deer-flow-devops"],permissions:{actions:"read"}});
  assert.ok(!JSON.stringify(out).includes("secret-test-token"));
});
test("explicit enable can dispatch only the fixed main workflow and reports run ID",async()=>{
  const {f,calls}=fake([old]);
  const [out]=await worker.schedule({...env,ENABLE_DISPATCH:"true"},slot,f,clock);
  assert.equal(out.action,"dispatched");
  assert.equal(out.runId,42);
  assert.deepEqual(calls.map(c=>c.method),["POST","GET","POST","DELETE"]);
  assert.deepEqual(JSON.parse(calls[0].body),{repositories:["deer-flow-devops"],permissions:{actions:"write"}});
  assert.match(calls[2].url,/\/repos\/deer-flow\/deer-flow-devops\/actions\/workflows\/poll-upstream-proposals.yml\/dispatches$/);
  assert.deepEqual(JSON.parse(calls[2].body),{ref:"main"});
});
test("enabled mode skips active and recently-triggered runs",async()=>{
  for(const runs of [[recent],[{...old,status:"in_progress"}]]) {
    const {f,calls}=fake(runs);
    const [out]=await worker.schedule({...env,ENABLE_DISPATCH:"true"},slot,f,clock);
    assert.match(out.action,/already-triggered|in-flight/);
    assert.deepEqual(calls.map(c=>c.method),["POST","GET","DELETE"]);
  }
});
test("failed read, unexpected permissions and ambiguous dispatch never retry; revoke token",async()=>{
  for(const options of [{getStatus:503},{permission:"read"},{status:503},{dispatchResponse:{}}]) {
    const {f,calls}=fake([old],options);
    await assert.rejects(worker.schedule({...env,ENABLE_DISPATCH:"true"},slot,f,clock));
    assert.equal(calls.at(-1).method,"DELETE");
    assert.ok(calls.filter(c=>c.url.endsWith("/dispatches")).length<=1);
  }
});
test("malformed enable setting aborts instead of dispatching",async()=>{
  const {f,calls}=fake([old]);
  await assert.rejects(worker.schedule({...env,ENABLE_DISPATCH:"yes"},slot,f,clock),/ENABLE_DISPATCH/);
  assert.equal(calls.length,0);
});
test("stale scheduled event does not query or dispatch",async()=>{
  const {f,calls}=fake([old]);
  const [out]=await worker.schedule({...env,ENABLE_DISPATCH:"true"},slot,f,slot+600_000);
  assert.equal(out.action,"stale-event");
  assert.equal(calls.length,0);
});

const halfHour = Date.parse("2026-12-23T14:00:00Z");
const twoTasks = ["poll-upstream-proposals.yml", "register-extensions.yml"];
function multiFake(histories={}, failWorkflow=null) {
  const calls=[];
  const f=async(url,req)=>{
    const method=req.method??"GET";
    calls.push({url,method,body:req.body});
    if(url.endsWith("/access_tokens")) return Response.json({token:"test",permissions:JSON.parse(req.body).permissions});
    if(url.endsWith("/installation/token")) return new Response(null,{status:204});
    const name=url.match(/workflows\/([^/]+)\//)?.[1];
    assert.ok(twoTasks.includes(name));
    if(url.includes("/runs?")) return Response.json({workflow_runs:histories[name]??[]},{status:name===failWorkflow?503:200});
    if(url.endsWith("/dispatches")) return Response.json({workflow_run_id:twoTasks.indexOf(name)+1});
    throw Error("unexpected request");
  };
  return {f,calls};
}
test("configuration drives the 10 and 30 minute schedules using one scoped token", async()=>{
  const {f,calls}=multiFake();
  const results=await worker.schedule({...env,ENABLE_DISPATCH:"true"},halfHour,f,halfHour+1000);
  assert.deepEqual(results.map(r=>[r.workflow,r.action]),twoTasks.map(w=>[w,"dispatched"]));
  assert.equal(calls.filter(c=>c.url.endsWith("/access_tokens")).length,1);
  assert.equal(calls.filter(c=>c.url.endsWith("/installation/token")).length,1);
  assert.deepEqual(calls.filter(c=>c.url.endsWith("/dispatches")).map(c=>JSON.parse(c.body)),[{ref:"main"},{ref:"main"}]);
});
test("registration is not queried on the intervening ten minute ticks",async()=>{
  for(const minutes of [10,20,40,50]){
    const time=halfHour+minutes*60_000;
    const {f,calls}=multiFake();
    const results=await worker.schedule(env,time,f,time+1000);
    assert.deepEqual(results.map(r=>r.workflow),[twoTasks[0]]);
    assert.ok(calls.every(c=>!c.url.includes(twoTasks[1])));
  }
});
test("one active task does not block another task",async()=>{
  const {f}=multiFake({[twoTasks[0]]:[{...old,status:"in_progress"}]});
  const results=await worker.schedule({...env,ENABLE_DISPATCH:"true"},halfHour,f,halfHour+1000);
  assert.deepEqual(results.map(r=>r.action),["in-flight","dispatched"]);
});
test("one failed task is reported, other task still executes, and token is revoked",async()=>{
  const {f,calls}=multiFake({},twoTasks[0]);
  const logged=[];
  await assert.rejects(worker.schedule({...env,ENABLE_DISPATCH:"true"},halfHour,f,halfHour+1000,r=>logged.push(r)));
  assert.deepEqual(logged.map(r=>r.action),["error","dispatched"]);
  assert.ok(calls.some(c=>c.url.endsWith(twoTasks[1]+"/dispatches")));
  assert.equal(calls.at(-1).method,"DELETE");
});
test("a stale 30 minute task never extends the ten minute event validity",async()=>{
  const {f,calls}=multiFake();
  const results=await worker.schedule(env,halfHour,f,halfHour+600_000);
  assert.deepEqual(results.map(r=>r.action),["stale-event","stale-event"]);
  assert.equal(calls.length,0);
});
test("invalid config fails closed before any dispatch",()=>{
  for(const config of [[{workflow:"../evil.yml",intervalMinutes:10}],[{workflow:"a.yml",intervalMinutes:11}],[{workflow:"a.yml",intervalMinutes:10},{workflow:"a.yml",intervalMinutes:30}],[{workflow:"a.yml",intervalMinutes:10,ref:"evil"}],[]]){
    assert.throws(()=>worker.validateTasks(config),/invalid|duplicate/i);
  }
  assert.deepEqual(worker.validateTasks([{workflow:"a.yml",intervalMinutes:10}]),[{workflow:"a.yml",intervalMinutes:10}]);
});
test("a due registration with a recent run is skipped independently",async()=>{
  const {f,calls}=multiFake({[twoTasks[1]]:[{...old,created_at:new Date(halfHour+500).toISOString()}]});
  const results=await worker.schedule({...env,ENABLE_DISPATCH:"true"},halfHour,f,halfHour+1000);
  assert.deepEqual(results.map(r=>r.action),["dispatched","already-triggered"]);
  assert.equal(calls.filter(c=>c.url.endsWith("/dispatches")).length,1);
});
test("both tasks are read-only in dry-run mode",async()=>{
  const {f,calls}=multiFake();
  const results=await worker.schedule(env,halfHour,f,halfHour+1000);
  assert.deepEqual(results.map(r=>r.action),["would-dispatch","would-dispatch"]);
  assert.deepEqual(JSON.parse(calls[0].body).permissions,{actions:"read"});
  assert.equal(calls.filter(c=>c.url.endsWith("/dispatches")).length,0);
});
