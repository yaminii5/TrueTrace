import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Badge, ChainStrip, KPICard, PubShell } from "./components/ui";

function FoundationPlaceholderPage() {
  return (
    <PubShell
      asideTitle="ProductEnsure Custody & Verification"
      asideBody="Cryptographic unit traceability from factory production through Distributor, Supplier, Dealer, and Retailer POS to consumer verification."
    >
      <div>
        <div className="flex-between" style={{ marginBottom: 16 }}>
          <Badge tone="ok" dot>
            Phase 1 Foundation Ready
          </Badge>
          <span className="mono muted">app.productensure</span>
        </div>
        <h2>B2B Portal Skeleton</h2>
        <p className="muted" style={{ marginBottom: 20 }}>
          Auth, partner onboarding, catalog, QR printing, custody workflows, and admin screens
          plug into this shell across Phases 2–8.
        </p>
        <div className="grid g-2" style={{ marginBottom: 20 }}>
          <KPICard label="Schema Tables" value={27} accent="green" />
          <KPICard label="Custody Tiers" value={5} accent="gold" />
        </div>
        <ChainStrip counts={{}} />
      </div>
    </PubShell>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<FoundationPlaceholderPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
