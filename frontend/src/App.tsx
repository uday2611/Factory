import { useEffect, useState, type FormEvent } from "react";
import { Activity, Boxes, ChevronRight, ClipboardList, Crosshair, Database, Factory, FileSearch, LayoutDashboard, Menu, Network, Search, X, type LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Empty, Failure, Loading, PageHeading } from "@/components/workspace";
import { Overview } from "@/pages/Overview";
import { Twin } from "@/pages/Twin";
import { BatchView, Production } from "@/pages/Production";
import { DataManagement } from "@/pages/DataManagement";
import { ModelAnalytics, GuidedDemo, DecisionTools } from "@/pages/Reporting";
import { Incidents } from "@/pages/Incidents";
import { InvestigationWorkspace } from "@/pages/InvestigationWorkspace";
import { ImpactAnalysis } from "@/pages/ImpactAnalysis";
import { fetchHealth, type HealthResponse } from "@/lib/health";
import { importData, isOverview, type FactoryOverview, type ImportResult } from "@/lib/api";
import { useResource } from "@/lib/useResource";

type Route = "overview" | "twin" | "production" | "incidents" | "investigation" | "impact" | "data" | "analytics" | "guided" | "tools";
const navGroups: { heading: string; items: { route: Route; label: string; icon: LucideIcon }[] }[] = [
  {
    heading: "OPERATIONS",
    items: [
      { route: "overview", label: "Factory overview", icon: LayoutDashboard },
      { route: "production", label: "Production explorer", icon: Boxes },
      { route: "twin", label: "Digital twin", icon: Network },
    ],
  },
  {
    heading: "INVESTIGATIONS",
    items: [
      { route: "incidents", label: "Incidents", icon: ClipboardList },
      { route: "investigation", label: "Investigation workspace", icon: FileSearch },
      { route: "guided", label: "Guided investigation", icon: FileSearch },
    ],
  },
  {
    heading: "ANALYTICS & DATA",
    items: [
      { route: "impact", label: "Impact analysis", icon: Crosshair },
      { route: "analytics", label: "Model analytics", icon: Activity },
      { route: "data", label: "Data management", icon: Database },
    ],
  },
];
const navigation = navGroups.flatMap(group => group.items);
function readLocation() {
  const [name, query = ""] = window.location.hash.replace(/^#\/?/, "").split("?");
  return { route: (name === "tools" || navigation.some(item => item.route === name)) ? name as Route : "overview" as Route, params: new URLSearchParams(query) };
}
type Health = { kind: "loading" } | { kind: "loaded"; response: HealthResponse } | { kind: "error" };

export default function App() {
  const [location, setLocation] = useState(readLocation);
  const [menu, setMenu] = useState(false);
  const [mobile, setMobile] = useState(() => window.matchMedia("(max-width: 760px)").matches);
  const [search, setSearch] = useState("");
  const [revision, setRevision] = useState(0);
  const [health, setHealth] = useState<Health>({ kind: "loading" });
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<ImportResult | null>(null);
  const [importError, setImportError] = useState("");
  const overview = useResource<FactoryOverview>("/factory/overview", revision, isOverview);
  const data = overview.result.status === "ready" ? overview.result.data : null;

  useEffect(() => {
    const listener = () => { setLocation(readLocation()); setMenu(false); };
    window.addEventListener("hashchange", listener);
    return () => window.removeEventListener("hashchange", listener);
  }, []);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 760px)");
    const listener = () => { setMobile(media.matches); if (!media.matches) setMenu(false); };
    media.addEventListener("change", listener);
    return () => media.removeEventListener("change", listener);
  }, []);
  useEffect(() => {
    if (!menu || !mobile) return;
    document.getElementById("app-sidebar")?.querySelector<HTMLAnchorElement>("a")?.focus();
    const listener = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMenu(false);
        window.requestAnimationFrame(() => document.getElementById("mobile-nav-toggle")?.focus());
      }
    };
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, [menu, mobile]);
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setHealth({ kind: "loading" });
    const timeout = window.setTimeout(() => controller.abort(), 8000);
    fetchHealth(controller.signal).then(response => { if (active) setHealth({ kind: "loaded", response }); }).catch(() => { if (active) setHealth({ kind: "error" }); }).finally(() => window.clearTimeout(timeout));
    return () => { active = false; window.clearTimeout(timeout); controller.abort(); };
  }, [revision]);
  function refresh() { setRevision(value => value + 1); }
  function closeNavigation() {
    setMenu(false);
    window.requestAnimationFrame(() => document.getElementById("mobile-nav-toggle")?.focus());
  }
  function navigate(route: Route, params: Record<string, string> = {}) {
    const query = new URLSearchParams(params).toString();
    window.location.hash = `/${route}${query ? `?${query}` : ""}`;
    setMenu(false);
  }
  function openBatch(id: number) { navigate("production", { batch: String(id) }); }
  function searchBatches(event: FormEvent) {
    event.preventDefault(); const value = search.trim();
    if (value) navigate("production", /^\d+$/.test(value) ? { batch: value } : { search: value });
  }
  async function loadFiles(files?: File[]) {
    if (importing) return;
    setImporting(true); setImportResult(null); setImportError("");
    try { const result = await importData(files); setImportResult(result); if (result.status === "imported") refresh(); }
    catch (error) { setImportError(error instanceof Error ? error.message : "The import request failed."); }
    finally { setImporting(false); }
  }
  function demo() { navigate("data"); void loadFiles(); }
  const connected = health.kind === "loaded" && health.response.database === "connected";
  const healthText = health.kind === "loading" ? "Checking connection" : health.kind === "error" ? "API unreachable" : connected ? "Operational" : "Database unavailable";
  const current = location.route === "tools" ? { label: "Decision support" } : navigation.find(item => item.route === location.route) ?? navigation[0];
  const batchId = location.params.get("batch");
  const batchSearch = location.params.get("search") ?? "";
  return <div className="app-shell">
    <a className="skip-link" href="#main-content" onClick={event => { event.preventDefault(); document.getElementById("main-content")?.focus(); }}>Skip to main content</a>
    {menu && <button className="mobile-overlay" aria-label="Close navigation overlay" onClick={closeNavigation} />}
    <aside id="app-sidebar" className={`sidebar ${menu ? "mobile-open" : ""}`} aria-label="Application sidebar" inert={mobile && !menu}>
      <div className="sidebar-scroll">
        <div className="brand">
          <div className="brand-mark"><Factory size={19} strokeWidth={1.8} /></div>
          <div><strong>FactoryTrace AI</strong><small>Manufacturing intelligence</small></div>
          <button className="mobile-close" aria-label="Close navigation" onClick={closeNavigation}><X size={20} /></button>
        </div>
        <div className="workspace-label">
          <span className="workspace-eyebrow">WORKSPACE</span>
          <strong>NovaForge Components</strong>
        </div>
        <nav aria-label="Main navigation">
          {navGroups.map(group => (
            <div key={group.heading} className="nav-group">
              <p className="nav-label">{group.heading}</p>
              {group.items.map(({ route, label, icon: Icon }) => (
                <a
                  key={route}
                  href={`#/${route}`}
                  className={`nav-link ${location.route === route ? "active" : ""}`}
                  aria-current={location.route === route ? "page" : undefined}
                  onClick={() => { setMenu(false); if (mobile) window.requestAnimationFrame(() => document.getElementById("main-content")?.focus()); }}
                >
                  <Icon size={17} strokeWidth={1.8} />
                  <span>{label}</span>
                </a>
              ))}
            </div>
          ))}
        </nav>
      </div>
      <div className="sidebar-bottom">
        <div className="sidebar-health">
          <span className={`connection-dot ${connected ? "online" : health.kind === "loading" ? "checking" : "offline"}`} />
          <div className="sidebar-health-copy">
            <strong>{healthText}</strong>
            <small>{connected ? "SQLite connected" : health.kind === "loaded" ? "API reachable" : health.kind === "error" ? "Connection unknown" : "Connecting to API"}</small>
          </div>
          <button aria-label="Refresh service health" className="sidebar-refresh" onClick={refresh}><Activity size={15} /></button>
        </div>
      </div>
    </aside>
    <div className="workspace-main" inert={mobile && menu}>
      <div className="mobile-bar">
        <div className="mobile-brand">
          <div className="brand-mark mobile-brand-mark"><Factory size={17} strokeWidth={1.8} /></div>
          <strong>FactoryTrace AI</strong>
        </div>
        <button id="mobile-nav-toggle" className="mobile-menu-pill" aria-expanded={menu} aria-controls="app-sidebar" aria-label="Open navigation" onClick={() => setMenu(value => !value)}>
          <Menu size={16} />
          <span>Menu</span>
        </button>
      </div>
      <header className="topbar">
        <div className="breadcrumb"><span>Workspace</span><span className="breadcrumb-sep">/</span><strong>{current.label}</strong></div>
        <form onSubmit={searchBatches} className="global-search" role="search">
          <Search size={15} />
          <input aria-label="Global batch search" placeholder="Search batch ID or code…" maxLength={100} value={search} onChange={event => setSearch(event.target.value)} />
          <button type="submit" aria-label="Search batches"><ChevronRight size={15} /></button>
        </form>
        <span className="simulation-label" title="Recorded simulation · Not live plant data"><span className="status-dot" /><span>Simulation</span></span>
        <Button className="top-load" onClick={demo} disabled={importing}>{importing ? "Loading…" : "Load demo"}</Button>
      </header>
      <main id="main-content" tabIndex={-1} className="content" aria-label={current.label}>
        {location.route === "overview" || location.route === "twin" ? data ? location.route === "overview" ? <Overview data={data} refresh={refresh} loadDemo={demo} busy={importing} openStage={id => navigate("twin", { stage: String(id) })} openBatch={openBatch} openIncidents={() => navigate("incidents")} /> : <Twin data={data} selected={Number(location.params.get("stage") ?? 1)} select={id => navigate("twin", { stage: String(id) })} openBatch={openBatch} refresh={refresh} /> : <><PageHeading eyebrow="NOVAFORGE COMPONENTS" title={location.route === "overview" ? "Factory overview" : "Manufacturing digital twin"} detail="Loading manufacturing records" />{overview.result.status === "error" ? <Failure message={overview.result.message} retry={refresh} /> : <Loading />}</> : null}
        {location.route === "production" && (batchId ? <BatchView key={batchId} batchId={batchId} revision={revision} back={() => navigate("production")} onCreated={refresh} /> : <Production key={batchSearch} initialSearch={batchSearch} revision={revision} openBatch={openBatch} />)}
        {location.route === "incidents" && <Incidents revision={revision} openBatch={openBatch} />}
        {location.route === "investigation" && <InvestigationWorkspace id={Number(location.params.get("id")) || null} batchId={batchId} select={incident => navigate("investigation", incident.latest_investigation_id ? { id: String(incident.latest_investigation_id) } : { batch: String(incident.batch_id) })} onOpen={id => navigate("investigation", { id: String(id) })} openBatch={openBatch} openImpact={id => navigate("impact", { id: String(id) })} />}
        {location.route === "impact" && <ImpactAnalysis id={Number(location.params.get("id")) || null} select={incident => { if (incident.latest_investigation_id) navigate("impact", { id: String(incident.latest_investigation_id) }); }} openWorkspace={id => navigate("investigation", { id: String(id) })} openBatch={openBatch} />}
        {location.route === "analytics" && <ModelAnalytics />}
        {location.route === "guided" && <GuidedDemo refresh={refresh} />}
        {location.route === "tools" && location.params.get("id") && <DecisionTools id={Number(location.params.get("id"))} />}
        {location.route === "data" && <DataManagement status={data?.data ?? null} busy={importing} result={importResult} error={importError} importFiles={loadFiles} />}
        {location.route === "tools" && !location.params.get("id") && <Empty heading="Select an investigation first" />}
        <div className="data-strip" aria-live="polite">
          <span className={`status-dot ${data?.data.has_data ? "data-online" : "data-neutral"}`} />
          <span>{overview.result.status === "loading" ? "Checking dataset" : overview.result.status === "error" ? "Data status unavailable" : data?.data.has_data ? "Manufacturing data loaded" : "No observations imported"}</span>
          <span aria-hidden="true">·</span>
          <span>Recorded simulation · Not live plant data</span>
        </div>
        <footer className="footer"><span>FactoryTrace AI · Team Nova</span><span>HACKDAY 2.0 · IND06</span></footer>
      </main>
    </div>
  </div>;
}
