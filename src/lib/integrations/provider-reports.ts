import { open } from "node:fs/promises";
import { constants } from "node:fs";
import { isAbsolute, join } from "node:path";

export const providers = [
  { id: "antislop", name: "AntiSlop", owner: "https://github.com/Parris-Tech-Services/AntiSlop", kind: "quality-suite", maxAge: 86400000 },
  { id: "forgegrid", name: "ForgeGrid", owner: "https://github.com/Parris-Tech-Services/ForgeGrid", kind: "provider-import", maxAge: 300000 },
  { id: "autopatch", name: "AutoPatch", owner: "https://github.com/Parris-Tech-Services/autopatch-windows", kind: "provider-import", maxAge: 3600000 },
  { id: "action1", name: "Action1", owner: "https://github.com/Parris-Tech-Services/Action1", kind: "action1", maxAge: 3600000 },
  { id: "fedora-doctor", name: "Fedora Doctor", owner: "https://github.com/Parris-Tech-Services/FedoraCrashDoctor", kind: "provider-import", maxAge: 86400000 },
  { id: "windows-doctor", name: "Windows Doctor", owner: "https://github.com/Parris-Tech-Services/hprobooktroubleshoot", kind: "provider-import", maxAge: 86400000 },
  { id: "mac-doctor", name: "Mac Doctor / local baseline", owner: "https://github.com/Parris-Tech-Services/AntiSlop", kind: "local-doctor", maxAge: 86400000 },
] as const;
type Provider = typeof providers[number];
export type ProviderReport = { id: Provider["id"]; name: string; owner: string; state: "not-configured" | "missing" | "invalid" | "stale" | "reported"; receivedAt?: string; detail: string; metrics: Record<string, number> };
const maxBytes = 16 * 1024 * 1024;
type Obj = Record<string, unknown>;
function object(value: unknown): Obj | undefined {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Obj : undefined;
}
function count(value: unknown): value is number { return typeof value === "number" && Number.isSafeInteger(value) && value >= 0; }
function counts(value: unknown, keys: string[]): Record<string, number> {
  const result: Record<string, number> = {};
  const data = object(value);
  for (const key of keys) { const n = data?.[key]; if (count(n)) result[key] = n; }
  return result;
}
function base(p: Provider): ProviderReport { return {id:p.id,name:p.name,owner:p.owner,state:"invalid",detail:"Report does not match the provider contract",metrics:{}}; }
function action1(data: Obj): Record<string, number> | undefined {
  if (data.tool !== "action1" || data.status !== "PATCH_POSTURE_NOT_VULNERABILITY_VERIFIED") return;
  const metrics = counts(data, ["host_count","total_reported","measured_hosts","hosts_needing_updates_observed"]);
  if (Object.keys(metrics).length !== 4) return;
  if (metrics.measured_hosts > metrics.host_count || metrics.host_count > metrics.total_reported || metrics.hosts_needing_updates_observed > metrics.measured_hosts) return;
  if (data.stats_complete === true && metrics.host_count === metrics.total_reported && metrics.measured_hosts === metrics.host_count && metrics.host_count > 0) Object.assign(metrics, counts(data.counts,["missing_critical_updates","missing_other_updates"]));
  return metrics;
}
function imported(p: Provider, data: Obj): Record<string, number> | undefined {
  if (data.provider !== p.id) return;
  const summary = object(data.summary);
  if (!summary) return;
  const expected = p.id === "forgegrid" ? "tls-pinned-observed" : "unverified-import";
  if (summary.status !== expected) return;
  const keys = p.id === "forgegrid" ? ["online","offline","unknown"] : p.id === "autopatch" ? ["pass","fail","unknown"] : p.id === "fedora-doctor" ? ["critical","warning","info"] : ["critical","high","medium","low","info","unknown"];
  const metrics = counts(summary.counts, keys);
  if (Object.keys(metrics).length === 0) return;
  return {...metrics,...counts(summary,["totalWorkers","findings","checkCount","pendingSecurity","pendingTotal","postureScore","coveragePercent"])};
}
function engineCounts(data: Obj): Record<string, number> | undefined {
  const results = object(data.results);
  if (!results) return;
  const metrics = {observed:0,skipped:0,unavailable:0,error:0,unknown:0};
  for (const value of Object.values(results)) {
    const status = object(value)?.status;
    if (typeof status === "string" && ["observed","skipped","unavailable","error"].includes(status)) metrics[status as keyof typeof metrics]++;
    else metrics.unknown++;
  }
  return metrics;
}
function metricsFor(p: Provider, data: Obj): Record<string, number> | undefined {
  if (p.kind === "action1") return action1(data);
  if (data.schema_version !== 1 || data.kind !== p.kind) return;
  if (p.kind === "provider-import") return imported(p,data);
  if (p.id === "mac-doctor") {
    const results=object(data.results), system=object(results?.system);
    if(system?.platform!=="darwin")return;
    const metrics=engineCounts(data);
    if(!metrics)return;
    if(system.status==="observed"){
      if(count(system.totalMemoryBytes)&&system.totalMemoryBytes>0)metrics.ram_total_MiB=Math.floor(system.totalMemoryBytes/1048576);
      if(count(system.freeMemoryBytes)&&count(system.totalMemoryBytes)&&system.freeMemoryBytes<=system.totalMemoryBytes)metrics.ram_free_MiB=Math.floor(system.freeMemoryBytes/1048576);
      if(count(system.logicalCpus)&&system.logicalCpus>0)metrics.logical_CPU_count=system.logicalCpus;
    }
    const output=(key:string)=>{const r=object(results?.[key]);return r?.status==="observed"&&typeof r.output==="string"?r.output:"";};
    const pct=(value:string|undefined)=>{if(value===undefined)return;const n=Number(value);return Number.isInteger(n)&&n>=0&&n<=100?n:undefined;};
    const memory=pct(output("memoryPressure").match(/System-wide memory free percentage:\s*(\d{1,3})%/i)?.[1]);
    if(memory!==undefined)metrics.memory_free_percent=memory;
    const dataLine=output("diskUsage").split("\n").find(line=>line.trimEnd().endsWith(" /System/Volumes/Data"));
    const used=pct(dataLine?.match(/\s(\d{1,3})%\s/)?.[1]);
    if(used!==undefined)metrics.data_volume_used_percent=used;
    return metrics;
  }
  return engineCounts(data);
}
export function summariseReport(p: Provider, value: unknown, receivedMs: number, now = Date.now()): ProviderReport {
  const result = base(p);
  const data = object(value);
  if (!data) return result;
  const metrics = metricsFor(p,data);
  if (!metrics || !Number.isFinite(receivedMs) || receivedMs > now + 60000) return result;
  const generated = p.kind === "action1" ? receivedMs : Date.parse(String(data.generated ?? ""));
  if (!Number.isFinite(generated) || generated > now + 60000) return result;
  const scanTime = object(data.summary)?.sourceGenerated;
  const sourceMs = typeof scanTime === "string" ? Date.parse(scanTime) : generated;
  if (!Number.isFinite(sourceMs) || sourceMs > now + 60000) return result;
  const age = now - Math.min(receivedMs,generated,sourceMs);
  const stale = age > p.maxAge;
  return {...result,state:stale?"stale":"reported",receivedAt:new Date(receivedMs).toISOString(),metrics,detail:stale?"Report is outside its freshness window; do not treat as current":"Local report receipt; source authenticity, scan age and device health are not independently verified"};
}
async function readOne(p: Provider, dir: string, now: number): Promise<ProviderReport> {
  const result = base(p);
  if (!dir) return {...result,state:"not-configured",detail:"Private report directory not configured"};
  if (!isAbsolute(dir)) return {...result,detail:"Report directory must be absolute"};
  try {
    const file = await open(join(dir,p.id+".json"), constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
      const stat = await file.stat();
      if (!stat.isFile() || stat.size > maxBytes) return result;
      const buffer = Buffer.alloc(stat.size + 1);
      const {bytesRead} = await file.read(buffer,0,buffer.length,0);
      if (bytesRead !== stat.size) return result;
      return summariseReport(p,JSON.parse(buffer.subarray(0,bytesRead).toString("utf8").replace(/^\uFEFF/,"")),stat.mtimeMs,now);
    } finally { await file.close(); }
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return {...result,state:"missing",detail:"No local report received"};
    return result;
  }
}
export function readProviderReports(dir = process.env.DADLAN_REPORT_DIR ?? "", now = Date.now()): Promise<ProviderReport[]> {
  return Promise.all(providers.map(p=>readOne(p,dir,now)));
}
