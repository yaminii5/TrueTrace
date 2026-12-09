import { useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { DevQrScannerWidget } from "./DevQrScannerWidget";

export interface NavGroup {
  label: string;
  items: Array<{
    to: string;
    label: string;
    badge?: string | number;
    badgeTone?: "red" | "amber";
  }>;
}

export interface AppShellProps {
  title: string;
  crumb: string;
  companyName: string;
  roleTag: string;
  userName: string;
  navGroups: NavGroup[];
  onSwitchCompany?: () => void;
  onLogout?: () => void;
  children: ReactNode;
}

export function AppShell({
  title,
  crumb,
  companyName,
  roleTag,
  userName,
  navGroups,
  onSwitchCompany,
  onLogout,
  children,
}: AppShellProps) {
  const [drawerOpen, setDrawerOpen] = useState(false);

  return (
    <div className="app-shell">
      <div
        className={`sb-backdrop ${drawerOpen ? "open" : ""}`}
        onClick={() => setDrawerOpen(false)}
      />
      <aside className={`sidebar ${drawerOpen ? "open" : ""}`}>
        <div className="sb-brand">
          <div className="sb-brand-mark">PE</div>
          <div>
            <div className="sb-brand-word">
              Product<span>Ensure</span>
            </div>
            <div className="sb-brand-sub">Custody &amp; Trust</div>
          </div>
        </div>

        <div className="sb-role">
          <div className="sb-role-avatar">{companyName.slice(0, 2).toUpperCase()}</div>
          <div>
            <div className="sb-role-name">{companyName}</div>
            <div className="sb-role-tag">{roleTag}</div>
          </div>
        </div>

        <nav className="sb-nav">
          {navGroups.map((group) => (
            <div key={group.label}>
              <div className="sb-label">{group.label}</div>
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to.split("/").length <= 2}
                  onClick={() => setDrawerOpen(false)}
                  className={({ isActive }) => `sb-link ${isActive ? "active" : ""}`}
                >
                  <span>{item.label}</span>
                  {item.badge !== undefined && (
                    <span className={`sb-badge ${item.badgeTone === "amber" ? "amber" : ""}`}>
                      {item.badge}
                    </span>
                  )}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="sb-foot">
          {onSwitchCompany && (
            <button type="button" className="sb-logout" onClick={onSwitchCompany}>
              Switch Company
            </button>
          )}
          {onLogout && (
            <button type="button" className="sb-logout" onClick={onLogout}>
              Sign out
            </button>
          )}
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="tb-left">
            <button
              type="button"
              className="tb-menu-btn"
              aria-label="Toggle navigation"
              onClick={() => setDrawerOpen((prev) => !prev)}
            >
              ☰
            </button>
            <div>
              <div className="tb-title">{title}</div>
              <div className="tb-crumb">{crumb}</div>
            </div>
          </div>
          <div className="tb-right">
            <div className="tb-user">
              <div className="tb-user-av">{userName.slice(0, 2).toUpperCase()}</div>
              <div>
                <div className="tb-user-name">{userName}</div>
                <div className="tb-user-role">{roleTag}</div>
              </div>
            </div>
          </div>
        </header>

        <main className="content">{children}</main>

        <footer className="footer-note">
          <span>ProductEnsure Platform</span>
          <span>Manufacturer → Distributor → Supplier → Dealer → Retailer</span>
        </footer>
      </div>
      <DevQrScannerWidget />
    </div>
  );
}

export function PubShell({
  asideTitle,
  asideBody,
  children,
}: {
  asideTitle: string;
  asideBody: string;
  children: ReactNode;
}) {
  return (
    <div className="pub-shell">
      <div className="pub-aside">
        <div className="sb-brand-mark" style={{ marginBottom: 24 }}>
          PE
        </div>
        <h1 style={{ color: "#fff", fontSize: 30, marginBottom: 12 }}>{asideTitle}</h1>
        <p style={{ color: "rgba(255,255,255,0.8)", maxWidth: 420 }}>{asideBody}</p>
      </div>
      <div className="pub-form-side">
        <div style={{ width: "100%", maxWidth: 380 }}>{children}</div>
      </div>
    </div>
  );
}
