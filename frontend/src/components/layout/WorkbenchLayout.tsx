import {
  BellRing,
  Database,
  FileText,
  GitCompare,
  LayoutDashboard,
  Menu,
  Radar,
  Search,
  Share2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  X,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, NavLink } from 'react-router-dom';
import { useHealth } from '../../hooks/usePharmQueries';
import { CommandSearchModal } from '../CommandSearchModal';

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>;
  end?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { to: '/', label: '全球态势概览', icon: LayoutDashboard, end: true },
  { to: '/radar', label: '突破与失败雷达', icon: BellRing },
  { to: '/aidd', label: 'AIDD 前沿', icon: Sparkles },
  { to: '/drugs', label: '抗癌药管线库', icon: Database },
  { to: '/targets', label: '靶点竞争格局', icon: Share2 },
  { to: '/trials', label: '临床试验追踪', icon: GitCompare },
  { to: '/evidence', label: '医学证据与终点', icon: FileText },
  { to: '/approvals', label: '监管获批与周报', icon: ShieldCheck },
  { to: '/admin', label: '采集与复核台', icon: SlidersHorizontal },
];

function SidebarContent({
  onNavigate,
  healthStatus,
}: {
  onNavigate?: () => void;
  healthStatus: 'ok' | 'loading' | 'error';
}) {
  return (
    <div className="flex flex-col justify-between h-full">
      <div className="flex flex-col">
        <div className="h-14 px-4 border-b border-hairline-border flex items-center justify-between">
          <Link to="/" onClick={onNavigate} className="flex items-center gap-2">
            <div className="w-7 h-7 rounded bg-deep-teal text-on-deep-teal flex items-center justify-center shrink-0">
              <Radar className="w-4 h-4" strokeWidth={1.5} />
            </div>
            <div className="flex flex-col">
              <span className="text-[14px] leading-none font-semibold text-slate-ink">PharmRadar</span>
              <span className="text-[12px] leading-[16px] text-slate-muted">抗癌药情报工作台</span>
            </div>
          </Link>
        </div>

        <nav className="p-2 flex flex-col gap-1" aria-label="工作台模块">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                onClick={onNavigate}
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
                    <span className="truncate">{item.label}</span>
                  </>
                )}
              </NavLink>
            );
          })}
        </nav>
      </div>

      <div className="p-4 border-t border-hairline-border flex flex-col gap-1">
        <div className="flex items-center justify-between">
          <span className="text-[12px] font-medium text-slate-ink">
            {healthStatus === 'ok'
              ? '后端服务连接正常'
              : healthStatus === 'loading'
                ? '正在检测后端连接'
                : '后端服务未连接'}
          </span>
          <span
            className={`w-2 h-2 rounded-full ${
              healthStatus === 'ok'
                ? 'bg-deep-teal'
                : healthStatus === 'loading'
                  ? 'bg-warning-30'
                  : 'bg-error-30'
            }`}
            aria-label="后端状态指示"
          />
        </div>
        <span className="text-[12px] text-slate-muted">CT.gov · openFDA · PubMed</span>
      </div>
    </div>
  );
}

export function WorkbenchLayout({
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
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [cmdkOpen, setCmdkOpen] = useState(false);
  const healthQuery = useHealth();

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
          aria-label="移动端导航菜单"
        >
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            aria-label="关闭导航菜单"
            className="absolute top-3 right-3 w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink"
          >
            <X className="w-4 h-4" strokeWidth={1.5} />
          </button>
          <SidebarContent onNavigate={() => setMobileNavOpen(false)} healthStatus={healthStatus} />
        </aside>
      ) : null}

      {/* Desktop Left Navigation Sidebar */}
      <aside className="hidden lg:flex w-52 shrink-0 min-h-screen flex-col bg-panel-white border-r border-hairline-border">
        <SidebarContent healthStatus={healthStatus} />
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-14 bg-panel-white border-b border-hairline-border px-4 lg:px-6 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label="打开导航菜单"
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
              onClick={() => setCmdkOpen(true)}
              className="hidden sm:inline-flex items-center gap-2 px-2.5 py-1.5 rounded bg-lab-canvas border border-hairline-border text-[13px] text-slate-muted hover:border-deep-teal transition-colors duration-150 ease-out"
            >
              <Search className="w-3.5 h-3.5" strokeWidth={1.5} />
              <span>全局检索</span>
              <kbd className="font-mono text-[12px] px-1 rounded bg-panel-white border border-hairline-border text-slate-ink">
                ⌘K
              </kbd>
            </button>
            {actions}
          </div>
        </header>

        <div className="flex-1 min-w-0 flex flex-col">{children}</div>
      </div>

      <CommandSearchModal open={cmdkOpen} onClose={() => setCmdkOpen(false)} />
    </div>
  );
}
