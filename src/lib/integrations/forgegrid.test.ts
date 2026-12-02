import {it,expect} from "vitest";import {workerObservation} from "./forgegrid";
const now=Date.parse("2026-12-02T00:00:00Z");
it("requires fresh recorded worker heartbeat",()=>{expect(workerObservation({status:"online",last_seen:new Date(now-10000).toISOString()},now).state).toBe("online");expect(workerObservation({status:"online",last_seen:new Date(now-16000).toISOString()},now).state).toBe("unknown");expect(workerObservation({status:"online"},now).state).toBe("unknown");});
