import { useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { getCustomerVerifyScannerUrl } from "../../config";
import { DevQrScannerWidget } from "./DevQrScannerWidget";
import { SignOutIcon, SwitchCompanyIcon } from "./NavIcons";

export interface NavGroup {
  label: string;
  items: Array<{
    to: string;
    label: string;
    icon?: ReactNode;
    badge?: string | number;
    badgeTone?: "red" | "amber" | "neutral";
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

const SIDEBAR_COLLAPSED_KEY = "pe_sidebar_collapsed";

function readCollapsedPref(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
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
  const [collapsed, setCollapsed] = useState<boolean>(readCollapsedPref);

  function toggleCollapsed() {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(SIDEBAR_COLLAPSED_KEY, next ? "1" : "0");
      } catch {
        // Ignore storage restrictions
      }
      return next;
    });
  }

  return (
    <div className="app-shell">
      <div
        className={`sb-backdrop ${drawerOpen ? "open" : ""}`}
        onClick={() => setDrawerOpen(false)}
      />
      <aside className={`sidebar ${drawerOpen ? "open" : ""} ${collapsed ? "is-collapsed" : ""}`.trim()}>
        <div className="sb-brand">
          <div className="sb-brand-identity" data-tooltip="ProductEnsure">
            <div className="sb-brand-mark">PE</div>
            <div className="sb-brand-text">
              <div className="sb-brand-word">
                Product<span>Ensure</span>
              </div>
              <div className="sb-brand-sub">Custody &amp; Trust</div>
            </div>
          </div>
          <button
            type="button"
            className="sb-collapse-btn"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={toggleCollapsed}
          >
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              {collapsed ? (
                <polyline points="9 18 15 12 9 6" />
              ) : (
                <polyline points="15 18 9 12 15 6" />
              )}
            </svg>
          </button>
          <button
            type="button"
            className="sb-close-btn"
            aria-label="Close navigation"
            onClick={() => setDrawerOpen(false)}
          >
            ✕
          </button>
        </div>

        <div className="sb-role" data-tooltip={`${companyName} · ${roleTag}`}>
          <div className="sb-role-avatar">{companyName.slice(0, 2).toUpperCase()}</div>
          <div className="sb-role-meta">
            <div className="sb-role-name">{companyName}</div>
            <div className="sb-role-tag">{roleTag}</div>
          </div>
        </div>

        <nav className="sb-nav">
          {navGroups.map((group) => (
            <div key={group.label} className="sb-nav-group">
              <div className="sb-label">{group.label}</div>
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to.split("/").length <= 2}
                  aria-label={item.label}
                  data-tooltip={`${item.label}${item.badge !== undefined ? ` (${item.badge})` : ""}`}
                  onClick={() => setDrawerOpen(false)}
                  className={({ isActive }) => `sb-link ${isActive ? "active" : ""}`}
                >
                  <span className="sb-link-icon" aria-hidden="true">
                    {item.icon ?? <span className="sb-link-dot" />}
                  </span>
                  <span className="sb-link-label">{item.label}</span>
                  {item.badge !== undefined && (
                    <span
                      aria-hidden="true"
                      className={`sb-badge ${
                        item.badgeTone === "amber"
                          ? "amber"
                          : item.badgeTone === "neutral"
                            ? "neutral"
                            : ""
                      }`.trim()}
                    >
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
            <button
              type="button"
              className="sb-logout"
              aria-label="Switch Company"
              data-tooltip="Switch Company"
              onClick={onSwitchCompany}
            >
              <span className="sb-link-icon" aria-hidden="true">
                <SwitchCompanyIcon />
              </span>
              <span className="sb-logout-label">Switch Company</span>
            </button>
          )}
          {onLogout && (
            <button
              type="button"
              className="sb-logout"
              aria-label="Sign out"
              data-tooltip="Sign out"
              onClick={onLogout}
            >
              <span className="sb-link-icon" aria-hidden="true">
                <SignOutIcon />
              </span>
              <span className="sb-logout-label">Sign out</span>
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
            <div className="tb-heading">
              <div className="tb-title">{title}</div>
              <div className="tb-crumb">{crumb}</div>
            </div>
          </div>
          <div className="tb-right">
            <div className="tb-user" title={`${userName} · ${roleTag}`}>
              <div className="tb-user-av">{userName.slice(0, 2).toUpperCase()}</div>
              <div className="tb-user-meta">
                <div className="tb-user-name">{userName}</div>
                <div className="tb-user-role">{roleTag}</div>
              </div>
            </div>
          </div>
        </header>

        <main className="content">{children}</main>

        <footer className="footer-note">
          <span>ProductEnsure Platform</span>
          <a
            href={getCustomerVerifyScannerUrl()}
            target="_blank"
            rel="noopener noreferrer"
            style={{ color: "inherit", textDecoration: "underline" }}
          >
            Customer Verify Scanner ↗
          </a>
        </footer>
      </div>
      {import.meta.env.DEV && <DevQrScannerWidget />}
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
