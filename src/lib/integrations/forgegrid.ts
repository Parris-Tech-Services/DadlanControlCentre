import { readFile } from "node:fs/promises";
import type { IntegrationObservation, Machine } from "../types";

const dataPath = process.env.FORGEGRID_DATA_PATH || "/home/josh/dev/6 Laptops/ForgeGrid/forgegrid-data";

type Worker = { node_name?: string; status?: string; last_seen?: string; id?: string };
type Job = { worker_id?: string; task?: string; status?: string };

async function readJson<T>(name: string): Promise<T | undefined> {
  try { return JSON.parse(await readFile(`${dataPath}/${name}`, "utf8")) as T; } catch { return undefined; }
}

function workerMatchesMachine(worker: Worker, machine: Machine): boolean {
  if (!worker.node_name) return false;
  const nodeName = worker.node_name.toLowerCase();
  return nodeName === machine.hostname.toLowerCase() || nodeName === machine.name.toLowerCase();
}

function findWorker(workers: Record<string, Worker>, machine: Machine): Worker | undefined {
  return Object.values(workers).find((worker) => workerMatchesMachine(worker, machine));
}

export function workerObservation(worker: Worker, now = Date.now()): IntegrationObservation {
  const age = now - Date.parse(worker.last_seen ?? "");
  if (!Number.isFinite(age) || age < -60000 || age > 15000) return {state:"unknown",label:"Stale worker record",observedAt:worker.last_seen,detail:"Local state is not a live heartbeat"};
  if (worker.status === "online") {
    return { state: "online", label: "Worker online", observedAt: worker.last_seen, detail: worker.node_name };
  }
  if (worker.status === "offline") return { state: "offline", label: "Worker offline", observedAt: worker.last_seen, detail: worker.node_name };
  return {state:"unknown",label:"Unknown worker state",observedAt:worker.last_seen};
}

export async function readForgeGridObservations(machine: Machine): Promise<IntegrationObservation> {
  const workers = await readJson<Record<string, Worker>>("workers.json");
  if (!workers) return { state: "unavailable", label: "Unavailable", observedAt: new Date().toISOString(), detail: "ForgeGrid state is not readable" };
  const match = findWorker(workers, machine);
  if (!match) return { state: "unknown", label: "Unknown", observedAt: new Date().toISOString(), detail: "No worker identity matches this hostname" };
  return workerObservation(match);
}

export async function readForgeGridHealth(): Promise<{ state: "healthy" | "degraded" | "unavailable"; detail: string }> {
  const [workers, jobs] = await Promise.all([readJson<Record<string, Worker>>("workers.json"), readJson<Record<string, Job>>("jobs.json")]);
  if (!workers || !jobs) return { state: "unavailable", detail: "Local coordinator state unavailable" };
  const online = Object.values(workers).filter((worker) => workerObservation(worker).state === "online").length;
  return { state: online > 0 ? "healthy" : "degraded", detail: `${online} worker${online === 1 ? "" : "s"} with recent online heartbeat in local state (not a coordinator API probe)` };
}
