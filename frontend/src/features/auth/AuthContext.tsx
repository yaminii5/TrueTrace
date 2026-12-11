import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { apiRequest } from "../../lib/api";
import { clearAccessToken, refreshAccessToken, setAccessToken } from "../../lib/auth";
import type { ApiProblemError } from "../../lib/errors";
import type {
  AccessTokenResponse,
  LoginResponse,
  MembershipItem,
  MeResponse,
  SessionPayload,
  UserSummary,
} from "../../lib/types";

export interface AuthState {
  loading: boolean;
  me: MeResponse | null;
  pendingTicket: string | null;
  pendingUser: UserSummary | null;
  pendingMemberships: MembershipItem[];
  suspendedNotice: string | null;
  handleLoginSuccess: (loginData: LoginResponse) => Promise<string>;
  handleSessionOnly: (session: SessionPayload) => Promise<string>;
  selectCompany: (companyId: string | null) => Promise<string>;
  reloadMe: () => Promise<MeResponse | null>;
  logout: () => Promise<void>;
  notifyCompanySuspended: (err: ApiProblemError) => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function resolveHomeRoute(me: MeResponse | null): string {
  if (!me) return "/login";
  if (!me.active_company) {
    return me.user.platform_role !== "NONE" ? "/admin" : "/login";
  }
  switch (me.active_company.type) {
    case "MANUFACTURER":
      return "/manufacturer";
    case "DISTRIBUTOR":
    case "SUPPLIER":
    case "DEALER":
      return "/custody";
    case "RETAILER":
      return "/retailer";
    default:
      return "/login";
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [me, setMe] = useState<MeResponse | null>(null);
  const [pendingTicket, setPendingTicket] = useState<string | null>(null);
  const [pendingUser, setPendingUser] = useState<UserSummary | null>(null);
  const [pendingMemberships, setPendingMemberships] = useState<MembershipItem[]>([]);
  const [suspendedNotice, setSuspendedNotice] = useState<string | null>(null);

  const notifyCompanySuspended = useCallback((err: ApiProblemError) => {
    setSuspendedNotice(err.message);
  }, []);

  const reloadMe = useCallback(async (): Promise<MeResponse | null> => {
    try {
      const profile = await apiRequest<MeResponse>("/api/v1/me");
      setMe(profile);
      if (Array.isArray(profile.memberships)) {
        setPendingMemberships(profile.memberships);
      }
      if (profile.active_company?.status === "SUSPENDED") {
        setSuspendedNotice(
          "Your company account is currently suspended by Platform Operations. Read-only mode is active.",
        );
      } else {
        setSuspendedNotice(null);
      }
      return profile;
    } catch {
      clearAccessToken();
      setMe(null);
      return null;
    }
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      const token = await refreshAccessToken();
      if (!active) return;
      if (token) {
        await reloadMe();
      }
      if (active) setLoading(false);
    })();
    return () => {
      active = false;
    };
  }, [reloadMe]);

  const handleSessionOnly = useCallback(
    async (session: SessionPayload): Promise<string> => {
      if (session.type === "TOKENS") {
        setAccessToken(session.access_token);
        setPendingTicket(null);
        const profile = await reloadMe();
        return resolveHomeRoute(profile);
      }
      setPendingTicket(session.login_ticket);
      return "/select-company";
    },
    [reloadMe],
  );

  const handleLoginSuccess = useCallback(
    async (loginData: LoginResponse): Promise<string> => {
      setPendingUser(loginData.user);
      setPendingMemberships(loginData.memberships);
      return handleSessionOnly(loginData.session);
    },
    [handleSessionOnly],
  );

  const selectCompany = useCallback(
    async (companyId: string | null): Promise<string> => {
      const body: { login_ticket?: string; company_id: string | null } = {
        company_id: companyId,
      };
      if (pendingTicket) {
        body.login_ticket = pendingTicket;
      }
      const res = await apiRequest<AccessTokenResponse>("/api/v1/auth/select-company", {
        method: "POST",
        body,
      });
      setAccessToken(res.access_token);
      setPendingTicket(null);
      const profile = await reloadMe();
      return resolveHomeRoute(profile);
    },
    [pendingTicket, reloadMe],
  );

  const logout = useCallback(async () => {
    try {
      await apiRequest<void>("/api/v1/auth/logout", { method: "POST" });
    } catch {
      // Clear local state regardless of network failure
    }
    clearAccessToken();
    setMe(null);
    setPendingTicket(null);
    setPendingUser(null);
    setPendingMemberships([]);
    setSuspendedNotice(null);
  }, []);

  const value = useMemo<AuthState>(
    () => ({
      loading,
      me,
      pendingTicket,
      pendingUser,
      pendingMemberships,
      suspendedNotice,
      handleLoginSuccess,
      handleSessionOnly,
      selectCompany,
      reloadMe,
      logout,
      notifyCompanySuspended,
    }),
    [
      loading,
      me,
      pendingTicket,
      pendingUser,
      pendingMemberships,
      suspendedNotice,
      handleLoginSuccess,
      handleSessionOnly,
      selectCompany,
      reloadMe,
      logout,
      notifyCompanySuspended,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
