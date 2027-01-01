import {describe,it,expect} from "vitest";
import {mkdtemp,writeFile,rm,symlink} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {providers,summariseReport,readProviderReports} from "./provider-reports";
const now=Date.parse("2026-12-02T02:54:00Z");
const p=providers.find(x=>x.id==="autopatch")!;
const report={schema_version:1,kind:"provider-import",provider:"autopatch",generated:new Date(now).toISOString(),summary:{status:"unverified-import",counts:{pass:3,fail:1,unknown:1,secret:10},pendingSecurity:2,raw:"PRIVATE"}};
describe("provider evidence",()=>{
 it("shows allowlisted counts only and never says healthy",()=>{const r=summariseReport(p,report,now,now);expect(r.state).toBe("reported");expect(r.metrics).toEqual({pass:3,fail:1,unknown:1,pendingSecurity:2});expect(JSON.stringify(r)).not.toContain("PRIVATE");});
 it("rejects wrong provider, malformed or future timestamps",()=>{expect(summariseReport(p,{...report,provider:"forgegrid"},now,now).state).toBe("invalid");expect(summariseReport(p,{...report,generated:"bad"},now,now).state).toBe("invalid");expect(summariseReport(p,report,now+120000,now).state).toBe("invalid");});
 it("uses older receipt or generated timestamp",()=>{expect(summariseReport(p,report,now-7200000,now).state).toBe("stale");expect(summariseReport(p,{...report,generated:new Date(now-7200000).toISOString()},now,now).state).toBe("stale");});
 it("preserves partial Action1 coverage",()=>{const a=providers.find(x=>x.id==="action1")!;const r=summariseReport(a,{tool:"action1",status:"PATCH_POSTURE_NOT_VULNERABILITY_VERIFIED",host_count:2,total_reported:4,measured_hosts:2,hosts_needing_updates_observed:1,stats_complete:false,counts:{missing_critical_updates:0}},now,now);expect(r.metrics.total_reported).toBe(4);expect(r.metrics.missing_critical_updates).toBeUndefined();});
 it("does not mistake a non-Mac baseline for Mac evidence",()=>{const mac=providers.find(x=>x.id==="mac-doctor")!;const d={schema_version:1,kind:"local-doctor",generated:new Date(now).toISOString(),results:{system:{status:"observed",platform:"linux"}}};expect(summariseReport(mac,d,now,now).state).toBe("invalid");d.results.system.platform="darwin";expect(summariseReport(mac,d,now,now).state).toBe("reported");});
 it("reports absent config, missing files, invalid JSON and rejects symlinks",async()=>{expect((await readProviderReports(""))[0].state).toBe("not-configured");const dir=await mkdtemp(join(tmpdir(),"dadlan-reports-"));try{await writeFile(join(dir,"autopatch.json"),"{invalid");await writeFile(join(dir,"other.json"),JSON.stringify(report));await symlink(join(dir,"other.json"),join(dir,"forgegrid.json"));const rows=await readProviderReports(dir);expect(rows.find(x=>x.id==="autopatch")?.state).toBe("invalid");expect(rows.find(x=>x.id==="forgegrid")?.state).toBe("invalid");expect(rows.find(x=>x.id==="action1")?.state).toBe("missing");}finally{await rm(dir,{recursive:true,force:true});}});
});

it("does not refresh a historical Fedora scan by importing it again",()=>{const fedora=providers.find(x=>x.id==="fedora-doctor")!;const data={schema_version:1,kind:"provider-import",provider:"fedora-doctor",generated:new Date(now).toISOString(),summary:{status:"unverified-import",counts:{critical:1,warning:4,info:5},sourceGenerated:new Date(now-172800000).toISOString()}};expect(summariseReport(fedora,data,now,now).state).toBe("stale");});

it("shows only observed numeric Mac metrics; does not leak raw outputs",()=>{
 const mac=providers.find(x=>x.id==="mac-doctor")!;
 const d={schema_version:1,kind:"local-doctor",generated:new Date(now).toISOString(),results:{
  system:{status:"observed",platform:"darwin",totalMemoryBytes:8589934592,freeMemoryBytes:1073741824,logicalCpus:4},
  memoryPressure:{status:"observed",output:"System-wide memory free percentage: 62%"},
  diskUsage:{status:"observed",output:"/dev/disk3 100G 30G 70G 30% 0 0 0% /System/Volumes/Data"},
  processes:{status:"observed",output:"PRIVATE process name"}
 }};
 const r=summariseReport(mac,d,now,now);
 expect(r.metrics).toMatchObject({ram_total_MiB:8192,ram_free_MiB:1024,logical_CPU_count:4,memory_free_percent:62,data_volume_used_percent:30});
 expect(JSON.stringify(r)).not.toContain("PRIVATE");
 d.results.memoryPressure.status="unknown";d.results.diskUsage.output="invalid 999% /System/Volumes/Data";
 const missing=summariseReport(mac,d,now,now);
 expect(missing.metrics.memory_free_percent).toBeUndefined();expect(missing.metrics.data_volume_used_percent).toBeUndefined();
});
