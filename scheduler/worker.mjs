// Scheduled-only Cloudflare Worker. Dispatch is disabled unless explicitly enabled.
import configuredTasks from "./tasks.json" with { type: "json" };

const REPO = "deer-flow/deer-flow-devops";
const API = "https://api.github.com";
const SLOT_MS = 600_000;
const enc = new TextEncoder();
function b64url(bytes) {
  return btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/=/g,"").replace(/\+/g,"-").replace(/\//g,"_");
}
export async function appJwt(env, now=Math.floor(Date.now()/1000)) {
  if (!env.GITHUB_APP_PRIVATE_KEY || !env.GITHUB_APP_CLIENT_ID) throw Error("missing app credentials");
  const pem = env.GITHUB_APP_PRIVATE_KEY.trim();
  const match = pem.match(/^-----BEGIN PRIVATE KEY-----([\s\S]+)-----END PRIVATE KEY-----$/);
  if (!match) throw Error("expected PKCS#8 PEM; convert with openssl pkcs8");
  const key = await crypto.subtle.importKey("pkcs8", Uint8Array.from(atob(match[1].replace(/\s/g,"")), c=>c.charCodeAt(0)), {name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"}, false, ["sign"]);
  const data = b64url(enc.encode(JSON.stringify({alg:"RS256",typ:"JWT"})))+"."+b64url(enc.encode(JSON.stringify({iat:now-60,exp:now+540,iss:env.GITHUB_APP_CLIENT_ID})));
  return data+"."+b64url(await crypto.subtle.sign("RSASSA-PKCS1-v1_5",key,enc.encode(data)));
}
async function github(path, token, request={}, f=fetch) {
  const res=await f(API+path,{...request,redirect:"error",signal:AbortSignal.timeout(20_000),headers:{Accept:"application/vnd.github+json",Authorization:"Bearer "+token,"X-GitHub-Api-Version":"2026-03-10","User-Agent":"deerflow-scheduler","Content-Type":"application/json"}});
  if(!res.ok) throw Error("GitHub "+res.status+" "+path);
  return res.status===204 ? null : res.json();
}

function slotStart(scheduledTime) {
  if (!Number.isSafeInteger(scheduledTime) || scheduledTime < 0) throw Error("invalid scheduled time");
  return Math.floor(scheduledTime / SLOT_MS) * SLOT_MS;
}

function isStale(scheduledTime, now) {
  const slot = slotStart(scheduledTime);
  return now < slot || now >= slot + SLOT_MS;
}

// Only the current 10-minute slot may dispatch. Any nonterminal run
// observed in the fixed workflow's recent history blocks dispatch.
export function decide(runs, scheduledTime, now) {
  if (isStale(scheduledTime, now)) return "stale-event";
  if (!Array.isArray(runs)) throw Error("invalid workflow run list");
  for (const run of runs) {
    if (!Number.isSafeInteger(run?.id) || typeof run.status !== "string" ||
        !Number.isFinite(Date.parse(run.created_at))) throw Error("invalid workflow run");
  }
  if (runs.some(run => run.status !== "completed")) return "in-flight";
  if (runs.some(run => Date.parse(run.created_at) >= slotStart(scheduledTime))) return "already-triggered";
  return "due";
}

// This is a repository-owned, build-time configuration, not caller input.
export function validateTasks(tasks) {
  if (!Array.isArray(tasks) || tasks.length === 0) throw Error("invalid task config");
  const seen = new Set();
  for (const task of tasks) {
    if (!task || Object.keys(task).length !== 2 ||
        typeof task.workflow !== "string" || !/^[a-zA-Z0-9_-]+\.ya?ml$/.test(task.workflow) ||
        !Number.isSafeInteger(task.intervalMinutes) ||
        task.intervalMinutes < 10 || task.intervalMinutes > 1440 ||
        task.intervalMinutes % 10 !== 0) throw Error("invalid task config");
    if (seen.has(task.workflow)) throw Error("duplicate workflow in task config");
    seen.add(task.workflow);
  }
  return tasks;
}

async function runTask(task, result, scheduledTime, now, enabled, token, f) {
  if (isStale(scheduledTime, now())) return {...result,action:"stale-event"};
  const path = "/repos/" + REPO + "/actions/workflows/" + task.workflow;
  const data = await github(path+"/runs?branch=main&per_page=10",token,{},f);
  const runs = data?.workflow_runs;
  const action = decide(runs,scheduledTime,now());
  const latest = runs[0] ? {
    id:runs[0].id,status:runs[0].status,conclusion:runs[0].conclusion,created_at:runs[0].created_at
  } : null;
  const observed = {...result,latest,runCount:runs.length};
  if (action !== "due") return {...observed,action};
  if (!enabled) return {...observed,action:"would-dispatch"};

  // Never retry ambiguous dispatches in this tick. Each workflow retains
  // its own concurrency group and idempotency checks.
  if (isStale(scheduledTime,now())) return {...observed,action:"stale-event"};
  const dispatch = await github(path+"/dispatches",token,{
    method:"POST",body:JSON.stringify({ref:"main"})
  },f);
  if (!Number.isSafeInteger(dispatch?.workflow_run_id) || dispatch.workflow_run_id <= 0) {
    throw Error("dispatch response missing run ID; inspect GitHub before retrying");
  }
  return {...observed,action:"dispatched",runId:dispatch.workflow_run_id};
}

export async function schedule(env, scheduledTime, f=fetch, nowMs, report=()=>{}) {
  const enabled = env.ENABLE_DISPATCH === "true";
  if (env.ENABLE_DISPATCH !== undefined && env.ENABLE_DISPATCH !== "false" && !enabled) {
    throw Error("ENABLE_DISPATCH must be true, false or unset");
  }
  const now = () => nowMs ?? Date.now();
  const mode = enabled ? "dispatch" : "dry-run";
  const slot = slotStart(scheduledTime);
  const tasks = validateTasks(configuredTasks).filter(task => slot % (task.intervalMinutes * 60_000) === 0);
  const results = [];
  const base = task => ({mode,repo:REPO,workflow:task.workflow,slot:new Date(slot).toISOString()});
  const record = value => { results.push(value); report(value); };
  if (isStale(scheduledTime, now())) {
    for (const task of tasks) record({...base(task),action:"stale-event"});
    return results;
  }
  if (tasks.length === 0) return results;

  const id = String(env.GITHUB_INSTALLATION_ID);
  if (!/^\d+$/.test(id)) throw Error("invalid installation ID");
  const jwt = await appJwt(env);
  const permissions = {actions: enabled ? "write" : "read"};
  const access = await github("/app/installations/"+id+"/access_tokens", jwt, {
    method:"POST", body:JSON.stringify({repositories:["deer-flow-devops"],permissions})
  }, f);
  const token = access?.token;
  if (typeof token !== "string" || !token) throw Error("missing installation token");
  const failed = [];
  try {
    if (access.permissions?.actions !== permissions.actions ||
        Object.entries(access.permissions).some(([key,value]) =>
          key !== "actions" && !(key === "metadata" && value === "read"))) {
      throw Error("unexpected installation permissions");
    }
    for (const task of tasks) {
      try {
        record(await runTask(task,base(task),scheduledTime,now,enabled,token,f));
      } catch (error) {
        // A failed workflow lookup or dispatch cannot prevent an independent
        // task from being considered. Log only the task and sanitized outcome.
        record({...base(task),action:"error"});
        failed.push(error);
      }
    }
    if (failed.length) throw new AggregateError(failed, "scheduled workflow task failed");
    return results;
  } finally {
    await github("/installation/token",token,{method:"DELETE"},f);
  }
}

export default {
  async scheduled(controller, env) {
    await schedule(env,controller.scheduledTime,fetch,undefined,
      result => console.log(JSON.stringify(result)));
  }
};
