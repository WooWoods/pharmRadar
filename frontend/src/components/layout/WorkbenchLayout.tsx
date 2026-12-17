import {
  BellRing,
  Database,
  FileText,
  GitCompare,
  Globe,
  LayoutDashboard,
  Lock,
  LogOut,
  Menu,
  MessageSquare,
  PanelRightOpen,
  Radar,
  Search,
  Share2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  X,
} from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { Suspense, lazy, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, NavLink } from 'react-router-dom';
import { prefetchRouteData, useAdminAuth, useAdminLogoutMutation, useHealth } from '../../hooks/usePharmQueries';
import { useLocale } from '../../i18n/localeContext';
import { AgentWorkspaceProvider } from '../agent/workspace';
import { useAgentWorkspace } from '../agent/workspaceContext';
import { CommandSearchModal } from '../CommandSearchModal';

// The chat panel pulls in the markdown, KaTeX and highlighting libraries, so it
// is split into its own chunk instead of weighing down the workbench bundle.
const ChatPanel = lazy(() =>
  import('../chat/ChatPanel').then((module) => ({ default: module.ChatPanel })),
);
const ArtifactPanel = lazy(() =>
  import('../agent/ArtifactPanel').then((module) => ({ default: module.ArtifactPanel })),
);

interface NavItem {
  to: string;
  labelKey: string;
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>;
  end?: boolean;
  adminOnly?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { to: '/', labelKey: 'nav.dashboard', icon: LayoutDashboard, end: true },
  { to: '/radar', labelKey: 'nav.radar', icon: BellRing },
  { to: '/aidd', labelKey: 'nav.aidd', icon: Sparkles },
  { to: '/drugs', labelKey: 'nav.drugs', icon: Database },
  { to: '/targets', labelKey: 'nav.targets', icon: Share2 },
  { to: '/trials', labelKey: 'nav.trials', icon: GitCompare },
  { to: '/evidence', labelKey: 'nav.evidence', icon: FileText },
  { to: '/approvals', labelKey: 'nav.approvals', icon: ShieldCheck },
  { to: '/admin', labelKey: 'nav.admin', icon: SlidersHorizontal, adminOnly: true },
];

// Right-hand chat rail. Widths follow the right-panel sizes already used in the
// design (390px from xl, 430px from 2xl). Below xl the same panel is shown as a
// drawer instead, so exactly one ChatPanel instance is mounted at any time.
const CHAT_RAIL_CLASS = 'hidden xl:flex xl:w-[390px] 2xl:w-[430px]';
const XL_MEDIA_QUERY = '(min-width: 1280px)';
const CHAT_RAIL_STORAGE_KEY = 'pharmradar.chat.railOpen';

function readChatRailOpen(): boolean {
  try {
    return localStorage.getItem(CHAT_RAIL_STORAGE_KEY) !== 'false';
  } catch {
    return true;
  }
}

function writeChatRailOpen(open: boolean): void {
  try {
    localStorage.setItem(CHAT_RAIL_STORAGE_KEY, open ? 'true' : 'false');
  } catch {
    // Ignore storage errors (e.g. private browsing restrictions).
  }
}

function useIsXl(): boolean {
  const [isXl, setIsXl] = useState(() =>
    typeof window.matchMedia === 'function' ? window.matchMedia(XL_MEDIA_QUERY).matches : false,
  );

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const mediaQuery = window.matchMedia(XL_MEDIA_QUERY);
    const onChange = (event: MediaQueryListEvent) => setIsXl(event.matches);
    setIsXl(mediaQuery.matches);
    mediaQuery.addEventListener('change', onChange);
    return () => mediaQuery.removeEventListener('change', onChange);
  }, []);

  return isXl;
}

function SidebarContent({
  onNavigate,
  healthStatus,
  isAdmin,
  adminUsername,
  onLogout,
}: {
  onNavigate?: () => void;
  healthStatus: 'ok' | 'loading' | 'error';
  isAdmin: boolean;
  adminUsername?: string | null;
  onLogout: () => void;
}) {
  const { t } = useTranslation();
  const { locale, toggleLocale } = useLocale();
  const queryClient = useQueryClient();
  const visibleNavItems = NAV_ITEMS.filter((item) => !item.adminOnly || isAdmin);

  return (
    <div className="flex flex-col justify-between h-full">
      <div className="flex flex-col">
        <div className="h-14 px-4 border-b border-hairline-border flex items-center justify-between">
          <Link to="/" onClick={onNavigate} className="flex items-center gap-2">
            <div className="w-7 h-7 rounded bg-deep-teal text-on-deep-teal flex items-center justify-center shrink-0">
              <Radar className="w-4 h-4" strokeWidth={1.5} />
            </div>
            <div className="flex flex-col">
              <span className="text-[14px] leading-none font-semibold text-slate-ink">{t('common.appName')}</span>
              <span className="text-[12px] leading-[16px] text-slate-muted">{t('common.appSubtitle')}</span>
            </div>
          </Link>
        </div>

        <nav className="p-2 flex flex-col gap-1" aria-label={t('nav.ariaLabel')}>
          {visibleNavItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                onClick={onNavigate}
                onMouseEnter={() => prefetchRouteData(queryClient, item.to, locale)}
                onFocus={() => prefetchRouteData(queryClient, item.to, locale)}
                className={({ isActive }) =>
                  `flex items-center gap-2 px-2.5 py-2 rounded text-[13px] font-medium transition-colors duration-150 ease-out ${
                    isActive
                      ? 'bg-light-primary-container text-light-on-primary-container border border-primary-90'
                      : 'text-slate-muted hover:text-slate-ink hover:bg-lab-canvas border border-transparent'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    <Icon
                      className={`w-4 h-4 shrink-0 ${isActive ? 'text-deep-teal' : ''}`}
                      strokeWidth={1.5}
                    />
                    <span className="truncate">{t(item.labelKey)}</span>
                  </>
                )}
              </NavLink>
            );
          })}
        </nav>
      </div>

      <div className="p-4 border-t border-hairline-border flex flex-col gap-2">
        <div className="flex items-center justify-between">
          <span className="text-[12px] font-medium text-slate-ink">
            {healthStatus === 'ok'
              ? t('nav.backendOk')
              : healthStatus === 'loading'
                ? t('nav.backendLoading')
                : t('nav.backendError')}
          </span>
          <span
            className={`w-2 h-2 rounded-full ${
              healthStatus === 'ok'
                ? 'bg-deep-teal'
                : healthStatus === 'loading'
                  ? 'bg-warning-30'
                  : 'bg-error-30'
            }`}
            aria-label={t('nav.backendIndicator')}
          />
        </div>
        <span className="text-[12px] text-slate-muted">CT.gov · openFDA · PubMed</span>
        <div className="pt-1 flex items-center justify-between">
          <span className="text-[12px] text-slate-muted">{t('nav.language')}</span>
          <button
            type="button"
            onClick={toggleLocale}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-hairline-border bg-lab-canvas text-[12px] font-medium text-slate-ink hover:border-deep-teal transition-colors"
          >
            <Globe className="w-3 h-3 text-deep-teal" strokeWidth={1.5} />
            <span>{locale === 'zh' ? t('nav.switchToEn') : t('nav.switchToZh')}</span>
          </button>
        </div>
        {isAdmin ? (
          <div className="pt-2 mt-1 border-t border-hairline-border flex items-center justify-between gap-2">
            <span className="text-[12px] font-medium text-deep-teal truncate">
              {t('nav.adminUser', { username: adminUsername || 'admin' })}
            </span>
            <button
              type="button"
              onClick={onLogout}
              className="inline-flex items-center gap-1 text-[12px] text-slate-muted hover:text-slate-ink"
            >
              <LogOut className="w-3.5 h-3.5" strokeWidth={1.5} />
              <span>{t('nav.logout')}</span>
            </button>
          </div>
        ) : (
          <div className="pt-2 mt-1 border-t border-hairline-border">
            <Link
              to="/admin"
              onClick={onNavigate}
              className="inline-flex items-center gap-1.5 text-[12px] text-slate-muted hover:text-deep-teal transition-colors"
            >
              <Lock className="w-3.5 h-3.5" strokeWidth={1.5} />
              <span>{t('nav.adminLogin')}</span>
            </Link>
          </div>
        )}
      </div>
    </div>
  );
}

export function WorkbenchLayout(props: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <AgentWorkspaceProvider>
      <WorkbenchShell {...props} />
    </AgentWorkspaceProvider>
  );
}

function WorkbenchShell({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  const { t } = useTranslation();
  const { locale, toggleLocale } = useLocale();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [cmdkOpen, setCmdkOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [chatRailOpen, setChatRailOpen] = useState<boolean>(readChatRailOpen);
  const [chatRailMounted, setChatRailMounted] = useState<boolean>(chatRailOpen);
  const isXl = useIsXl();

  const setDesktopChatOpen = (next: boolean) => {
    setChatRailOpen(next);
    if (next) setChatRailMounted(true);
    writeChatRailOpen(next);
  };
  const healthQuery = useHealth();
  const adminAuthQuery = useAdminAuth();
  const logoutMutation = useAdminLogoutMutation();
  const { open: artifactPanelOpen } = useAgentWorkspace();

  const isAdmin = Boolean(adminAuthQuery.data?.authenticated && adminAuthQuery.data?.role === 'admin');
  const adminUsername = adminAuthQuery.data?.username;

  const healthStatus: 'ok' | 'loading' | 'error' = healthQuery.isLoading
    ? 'loading'
    : healthQuery.isError
      ? 'error'
      : 'ok';

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setCmdkOpen((prev) => !prev);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  return (
    <div className="min-h-screen flex bg-lab-canvas text-slate-ink">
      {/* Mobile Backdrop */}
      {mobileNavOpen ? (
        <div
          className="fixed inset-0 z-40 bg-slate-ink/30 lg:hidden"
          onClick={() => setMobileNavOpen(false)}
          aria-hidden="true"
        />
      ) : null}

      {/* Mobile Navigation Drawer */}
      {mobileNavOpen ? (
        <aside
          className="fixed inset-y-0 left-0 z-50 w-64 bg-panel-white border-r border-hairline-border flex flex-col lg:hidden"
          aria-label={t('nav.mobileAriaLabel')}
        >
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            aria-label={t('nav.closeMenu')}
            className="absolute top-3 right-3 w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink"
          >
            <X className="w-4 h-4" strokeWidth={1.5} />
          </button>
          <SidebarContent
            onNavigate={() => setMobileNavOpen(false)}
            healthStatus={healthStatus}
            isAdmin={isAdmin}
            adminUsername={adminUsername}
            onLogout={() => {
              logoutMutation.mutate();
              setMobileNavOpen(false);
            }}
          />
        </aside>
      ) : null}

      {/* Desktop Left Navigation Sidebar */}
      <aside className="hidden lg:flex w-52 shrink-0 min-h-screen flex-col bg-panel-white border-r border-hairline-border">
        <SidebarContent
          healthStatus={healthStatus}
          isAdmin={isAdmin}
          adminUsername={adminUsername}
          onLogout={() => logoutMutation.mutate()}
        />
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-14 bg-panel-white border-b border-hairline-border px-4 lg:px-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label={t('nav.openMenu')}
              className="lg:hidden inline-flex items-center justify-center w-8 h-8 rounded border border-hairline-border text-slate-ink hover:bg-neutral-95 shrink-0"
            >
              <Menu className="w-4 h-4" strokeWidth={1.5} />
            </button>
            <h1 className="text-[16px] leading-[24px] font-semibold text-slate-ink truncate">{title}</h1>
            {subtitle ? (
              <span className="hidden md:inline-block text-[13px] text-slate-muted truncate">{subtitle}</span>
            ) : null}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={toggleLocale}
              aria-label={locale === 'zh' ? 'Switch to English' : '切换为中文'}
              title={locale === 'zh' ? 'Switch to English' : '切换为中文'}
              data-testid="locale-toggle"
              className="inline-flex items-center gap-1 px-2 py-1.5 rounded bg-lab-canvas border border-hairline-border text-[12px] font-medium text-slate-ink hover:border-deep-teal hover:text-deep-teal transition-colors duration-150 ease-out shrink-0"
            >
              <Globe className="w-3.5 h-3.5 text-deep-teal" strokeWidth={1.5} />
              <span>{locale === 'zh' ? 'EN' : '中文'}</span>
            </button>
            <button
              type="button"
              onClick={() => setChatOpen(true)}
              aria-label={t('nav.openChat')}
              className="xl:hidden inline-flex items-center justify-center w-8 h-8 rounded border border-hairline-border text-slate-ink hover:bg-neutral-95 shrink-0"
            >
              <MessageSquare className="w-4 h-4" strokeWidth={1.5} />
            </button>
            <button
              type="button"
              onClick={() => setCmdkOpen(true)}
              className="hidden sm:inline-flex items-center gap-2 px-2.5 py-1.5 rounded bg-lab-canvas border border-hairline-border text-[13px] text-slate-muted hover:border-deep-teal transition-colors duration-150 ease-out"
            >
              <Search className="w-3.5 h-3.5" strokeWidth={1.5} />
              <span>{t('nav.globalSearch')}</span>
              <kbd className="font-mono text-[12px] px-1 rounded bg-panel-white border border-hairline-border text-slate-ink">
                ⌘K
              </kbd>
            </button>
            {isXl && !chatRailOpen ? (
              <button
                type="button"
                onClick={() => setDesktopChatOpen(true)}
                aria-label={t('nav.expandAssistant')}
                aria-expanded={false}
                title={t('nav.expandAssistant')}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded bg-lab-canvas border border-hairline-border text-[13px] font-medium text-slate-ink hover:border-deep-teal hover:text-deep-teal transition-colors duration-150 ease-out shrink-0"
              >
                <PanelRightOpen className="w-4 h-4 text-deep-teal" strokeWidth={1.5} />
                <span>{t('nav.assistantLabel')}</span>
              </button>
            ) : null}
            {actions}
          </div>
        </header>

        <div className="flex-1 min-w-0 flex flex-col">{children}</div>
      </div>

      {/* Artifact Panel — sits left of the chat rail, pushing the main content. */}
      {isXl && artifactPanelOpen ? (
        <Suspense fallback={<div className="w-[560px] shrink-0 bg-panel-white border-l border-hairline-border" />}>
          <ArtifactPanel variant="rail" chatRailOpen={chatRailOpen} />
        </Suspense>
      ) : null}

      {/* Right Chat Rail — pinned in the viewport while the page scrolls. */}
      {isXl && chatRailMounted ? (
        <aside
          aria-label={t('nav.chatArea')}
          data-slot="chat"
          aria-hidden={!chatRailOpen}
          className={
            chatRailOpen
              ? `${CHAT_RAIL_CLASS} shrink-0 self-start sticky top-0 h-screen flex-col bg-panel-white border-l border-hairline-border`
              : 'hidden'
          }
        >
          <Suspense fallback={<div className="h-full w-full bg-panel-white" />}>
            <ChatPanel onCollapse={() => setDesktopChatOpen(false)} />
          </Suspense>
        </aside>
      ) : null}

      {/* Chat Drawer — same panel below xl, where the rail is not shown. */}
      {!isXl && chatOpen ? (
        <>
          <div
            className="fixed inset-0 z-40 bg-slate-ink/30"
            onClick={() => setChatOpen(false)}
            aria-hidden="true"
          />
          <aside
            aria-label={t('nav.chatArea')}
            data-slot="chat"
            className="fixed inset-y-0 right-0 z-50 w-full max-w-[430px] flex flex-col bg-panel-white border-l border-hairline-border"
          >
            <Suspense fallback={<div className="h-full w-full bg-panel-white" />}>
              <ChatPanel onClose={() => setChatOpen(false)} />
            </Suspense>
          </aside>
        </>
      ) : null}

      {/* Artifact Drawer — full-screen above the chat drawer below xl. */}
      {!isXl && artifactPanelOpen ? (
        <Suspense fallback={null}>
          <ArtifactPanel variant="drawer" />
        </Suspense>
      ) : null}

      <CommandSearchModal open={cmdkOpen} onClose={() => setCmdkOpen(false)} />
    </div>
  );
}
