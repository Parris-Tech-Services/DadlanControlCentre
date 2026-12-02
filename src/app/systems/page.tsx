import Link from "next/link";
import { readProviderReports } from "@/lib/integrations/provider-reports";
export const dynamic = "force-dynamic";
export default async function SystemsPage() {
  const reports = await readProviderReports();
  return <main><header className="topbar"><Link className="back-link" href="/">← Fleet</Link><h1>Connected systems</h1></header>
    <section className="detail-hero"><div><p className="eyebrow">Canonical operations / private local reports</p><h2>One operations view</h2><p className="hero-copy">Each tool keeps ownership of its work. Receipts are not independent proof of machine health. Missing, stale and invalid evidence are never a pass.</p></div></section>
    <section className="machine-grid" aria-label="Provider report status">{reports.map(report=><article key={report.id} className="machine-card"><p className="eyebrow">{report.state}</p><h2>{report.name}</h2><p>{report.detail}</p>{report.receivedAt&&<p className="muted">Received {report.receivedAt}</p>}<dl>{Object.entries(report.metrics).map(([key,value])=><div className="signal" key={key}><dt>{key.replaceAll("_"," ")}</dt><dd>{value}</dd></div>)}</dl><a className="back-link" href={report.owner}>Owning project →</a></article>)}</section>
    <section className="detail-section"><h2>Shared portfolio and personal hub</h2><p>Use the existing <a className="back-link" href="https://github.com/joshualparris/JoshMemory/blob/main/docs/PORTFOLIO_TRIAGE_REGISTRY_2026-10-24.csv">JoshMemory repository register</a> and <a className="back-link" href="https://github.com/joshualparris/JoshMemory/blob/main/docs/MASTER_20_AGENT_EXECUTION_QUEUE_2026-10-25.csv">execution queue</a>. <a className="back-link" href="https://github.com/Parris-Tech-Services/JoshHub">JoshHub</a> owns personal navigation. No duplicated portfolio inventory is stored here.</p></section>
    <footer>Private local use only. No repair, patch or job-submission actions.</footer></main>;
}
