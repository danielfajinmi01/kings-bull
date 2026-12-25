import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CandlestickChart,
  Database,
  Download,
  Lock,
  LogOut,
  Plus,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import {
  AppState,
  AuthUser,
  CreateBotInput,
  SupabaseRuntimeConfig,
} from './types';
import {
  clearSupabaseConfig,
  getSavedSupabaseConfig,
  PaperDataClient,
  saveSupabaseConfig,
} from './lib/dataClient';
import { formatRelativeTime } from './lib/format';
import { TickerStrip } from './components/TickerStrip';
import { PortfolioStats } from './components/PortfolioStats';
import { TradingFlow } from './components/TradingFlow';
import { EquityChart } from './components/EquityChart';
import { BotCard } from './components/BotCard';
import { TradeLedger } from './components/TradeLedger';
import { CreateBotModal } from './components/CreateBotModal';
import { SupabaseModal } from './components/SupabaseModal';
import { AuthModal } from './components/AuthModal';

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
}

type ViewTab = 'overview' | 'bots' | 'history';

export function App() {
  const [supaCfg, setSupaCfg] = useState<SupabaseRuntimeConfig>(() =>
    getSavedSupabaseConfig()
  );
  const client = useMemo(() => new PaperDataClient(supaCfg), [supaCfg]);

  const [state, setState] = useState<AppState>({
    connectionMode: client.mode,
    connected: false,
    error: null,
    lastUpdatedAt: null,
    server: null,
    ticks: [],
    bots: [],
    trades: [],
    snapshots: {},
  });

  const [activeTab, setActiveTab] = useState<ViewTab>('overview');
  const [selectedBotId, setSelectedBotId] = useState<string>('all');
  const [busyId, setBusyId] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [initialLoading, setInitialLoading] = useState(true);
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [showAuth, setShowAuth] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [showSupabase, setShowSupabase] = useState(false);
  const [installEvent, setInstallEvent] = useState<BeforeInstallPromptEvent | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const canControl = client.mode === 'local' || authUser !== null;

  const notify = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => {
      setToast((prev) => (prev === msg ? null : prev));
    }, 3800);
  }, []);

  const refresh = useCallback(
    async (triggerTick = false): Promise<boolean> => {
      try {
        if (triggerTick && client.mode === 'local') {
          setRefreshing(true);
          await client.forceTick();
        }
        const data = await client.fetchState();
        setState({
          connectionMode: data.connectionMode,
          connected: true,
          error: null,
          lastUpdatedAt: new Date().toISOString(),
          server: data.server,
          ticks: data.ticks,
          bots: data.bots,
          trades: data.trades,
          snapshots: data.snapshots,
        });
        return true;
      } catch (err) {
        setState((prev) => ({
          ...prev,
          connectionMode: client.mode,
          connected: false,
          error: err instanceof Error ? err.message : 'Unable to reach paper bot engine',
        }));
        return false;
      } finally {
        setRefreshing(false);
        setInitialLoading(false);
      }
    },
    [client]
  );

  useEffect(() => {
    let active = true;
    void client.getAuthUser().then((user) => {
      if (active) setAuthUser(user);
    });
    const unsubAuth = client.onAuthStateChange((user) => {
      if (active) setAuthUser(user);
    });
    return () => {
      active = false;
      unsubAuth();
    };
  }, [client]);

  useEffect(() => {
    let cancelled = false;
    let retryTimer: number | undefined;
    setInitialLoading(true);

    const bootFetch = async (attempt = 0) => {
      const ok = await refresh();
      if (!ok && !cancelled && attempt < 2) {
        retryTimer = window.setTimeout(() => {
          void bootFetch(attempt + 1);
        }, 2000);
      }
    };

    void bootFetch();
    const unsub = client.subscribeRealtime(() => {
      void refresh();
    });
    const pollMs = client.mode === 'supabase' ? 15000 : 4000;
    const interval = window.setInterval(() => {
      void refresh();
    }, pollMs);

    return () => {
      cancelled = true;
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      unsub();
      window.clearInterval(interval);
    };
  }, [client, refresh]);

  useEffect(() => {
    const handler = (e: Event) => {
      e.preventDefault();
      setInstallEvent(e as BeforeInstallPromptEvent);
    };
    window.addEventListener('beforeinstallprompt', handler);
    return () => window.removeEventListener('beforeinstallprompt', handler);
  }, []);

  const latestTickIso = useMemo(() => {
    return state.ticks.reduce<string | null>((acc, t) => {
      if (!acc || Date.parse(t.updated_at) > Date.parse(acc)) return t.updated_at;
      return acc;
    }, null);
  }, [state.ticks]);

  const tickAgeSec = latestTickIso ? (Date.now() - Date.parse(latestTickIso)) / 1000 : Infinity;
  const engineLive = state.connected && tickAgeSec < 180;

  const handleInstall = async () => {
    if (!installEvent) return;
    await installEvent.prompt();
    await installEvent.userChoice;
    setInstallEvent(null);
  };

  const handleSignIn = async (email: string, password: string, remember60Days: boolean) => {
    const user = await client.signIn(email, password, remember60Days);
    setAuthUser(user);
    notify(
      remember60Days
        ? `Signed in as ${user.email} (remembered on this device for 60 days).`
        : `Signed in as ${user.email} for this browser session.`
    );
  };

  const handleSignOut = async () => {
    await client.signOut();
    setAuthUser(null);
    notify('Signed out — dashboard switched back to view-only mode.');
  };

  const handleBotAction = async (
    botId: string,
    action: 'pause' | 'resume' | 'reset' | 'delete'
  ) => {
    if (!canControl) {
      setShowAuth(true);
      return;
    }
    setBusyId(botId);
    try {
      await client.sendBotAction(botId, action);
      notify(
        client.mode === 'supabase'
          ? `Sent "${action}" command — the bot engine applies it on its next 10s cycle.`
          : `Bot ${action}d successfully.`
      );
      await refresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : `Failed to ${action} bot`);
    } finally {
      setBusyId(null);
    }
  };

  const handleCreateBot = async (input: CreateBotInput) => {
    await client.createBot(input);
    notify(
      client.mode === 'supabase'
        ? `Queued "${input.name}" — it will appear as soon as the bot engine is running.`
        : `Launched "${input.name}" on ${input.product}!`
    );
    await refresh();
  };

  const handleSaveSupabase = (cfg: SupabaseRuntimeConfig) => {
    saveSupabaseConfig(cfg);
    setSupaCfg(cfg);
    notify('Connected to Supabase Realtime!');
  };

  const handleDisconnectSupabase = () => {
    clearSupabaseConfig();
    setSupaCfg({ url: '', anonKey: '' });
    setAuthUser(null);
    notify('Switched to Local Engine mode.');
  };

  const statusClass = initialLoading
    ? 'stale'
    : !state.connected
    ? 'offline'
    : engineLive
    ? 'live'
    : 'stale';
  const statusLabel = initialLoading
    ? 'Connecting...'
    : !state.connected
    ? 'Disconnected'
    : engineLive
    ? 'Bot Engine Live'
    : 'Bot Engine Paused';

  const ownerExpiryTitle = authUser?.rememberUntil
    ? `Signed in as ${authUser.email} · remembered until ${new Date(authUser.rememberUntil).toLocaleDateString()}`
    : authUser
    ? `Signed in as ${authUser.email} (current session)`
    : '';

  return (
    <div className="app-shell">
      {/* Binance-style Top Navigation */}
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <CandlestickChart size={19} />
          </div>
          <div>
            <h1>
              KingsBull
              <span className="paper-pill">Paper Money</span>
            </h1>
            <p className="brand-sub">Simulated Crypto Trading Dashboard</p>
          </div>
        </div>

        <nav className="nav-tabs" aria-label="Dashboard sections">
          <button
            type="button"
            className={`nav-tab ${activeTab === 'overview' ? 'active' : ''}`}
            onClick={() => setActiveTab('overview')}
          >
            Overview
          </button>
          <button
            type="button"
            className={`nav-tab ${activeTab === 'bots' ? 'active' : ''}`}
            onClick={() => setActiveTab('bots')}
          >
            Bots ({state.bots.length})
          </button>
          <button
            type="button"
            className={`nav-tab ${activeTab === 'history' ? 'active' : ''}`}
            onClick={() => setActiveTab('history')}
          >
            History ({state.trades.length})
          </button>
        </nav>

        <div className="topbar-actions">
          <span className={`status-chip ${statusClass}`}>
            <span className={`pulse-dot ${statusClass === 'live' ? '' : statusClass === 'stale' ? 'stale' : 'off'}`} />
            {statusLabel}
          </span>

          {installEvent && (
            <button type="button" className="btn" onClick={handleInstall}>
              <Download size={14} /> Install
            </button>
          )}

          <button
            type="button"
            className="btn"
            onClick={() => setShowSupabase(true)}
            title="Database connection"
          >
            <Database size={14} color="#0ecb81" />
          </button>

          <button
            type="button"
            className="btn"
            disabled={refreshing}
            onClick={() => void refresh(true)}
            title="Refresh data"
          >
            <RefreshCw size={14} />
          </button>

          {client.mode === 'supabase' && !authUser ? (
            <button
              type="button"
              className="btn btn-gold"
              onClick={() => setShowAuth(true)}
            >
              <Lock size={14} /> Owner Login
            </button>
          ) : (
            <>
              {authUser && (
                <>
                  <span className="owner-chip" title={ownerExpiryTitle}>
                    <ShieldCheck size={14} /> Owner
                  </span>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => void handleSignOut()}
                    title={`Sign out (${authUser.email})`}
                    aria-label="Sign out"
                  >
                    <LogOut size={14} />
                  </button>
                </>
              )}
              <button
                type="button"
                className="btn btn-gold"
                onClick={() => setShowCreate(true)}
              >
                <Plus size={15} /> New Bot
              </button>
            </>
          )}
        </div>
      </header>

      {toast && <div className="banner info">{toast}</div>}

      {state.error && (
        <div className="banner">
          <span>{state.error}</span>
          <button type="button" className="btn btn-sm" onClick={() => void refresh()}>
            Retry
          </button>
        </div>
      )}

      {state.connected && !engineLive && latestTickIso && (
        <div className="banner warn">
          <span style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <AlertTriangle size={16} />
            <span>
              <strong>Bot engine is currently offline</strong> (last live price update{' '}
              {formatRelativeTime(latestTickIso)}). Start your Render worker or run{' '}
              <code className="mono">python3 -m bot.server</code> so bots resume trading live.
            </span>
          </span>
        </div>
      )}

      {/* Compact Live Coin Market Prices Strip (clearly separated from wallet cash & profit) */}
      <TickerStrip ticks={state.ticks} />

      {/* Always show Wallet & Profit Hero on Overview */}
      {activeTab === 'overview' && (
        <>
          <PortfolioStats
            bots={state.bots}
            trades={state.trades}
            selectedBotId={selectedBotId}
            onSelectBot={setSelectedBotId}
          />

          <TradingFlow bots={state.bots} engineLive={engineLive} />

          <EquityChart bots={state.bots} snapshots={state.snapshots} />

          <section>
            <div className="panel-header" style={{ marginBottom: 10 }}>
              <div>
                <h2 className="panel-title">Your Trading Bots ({state.bots.length})</h2>
                <p className="panel-sub">
                  Each card separates <strong>Bot Profit Made</strong> from <strong>Available Cash</strong> and{' '}
                  <strong>Money In Trade</strong>.
                </p>
              </div>
            </div>
            <div className="bots-grid">
              {state.bots.map((bot) => (
                <BotCard
                  key={bot.id}
                  bot={bot}
                  busy={busyId === bot.id}
                  canControl={canControl}
                  onAction={handleBotAction}
                  onRequireAuth={() => setShowAuth(true)}
                />
              ))}
            </div>
          </section>

          <TradeLedger trades={state.trades} bots={state.bots} />
        </>
      )}

      {activeTab === 'bots' && (
        <section>
          <div className="panel-header" style={{ marginBottom: 12 }}>
            <div>
              <h2 className="panel-title">All Paper Trading Bots ({state.bots.length})</h2>
              <p className="panel-sub">
                {canControl
                  ? 'Pause, resume, reset balances, or launch a custom $1,000 paper bot anytime.'
                  : 'Public view-only mode — sign in as owner to manage or create bots.'}
              </p>
            </div>
            {canControl ? (
              <button type="button" className="btn btn-gold" onClick={() => setShowCreate(true)}>
                <Plus size={15} /> Create Bot
              </button>
            ) : (
              <button type="button" className="btn btn-gold" onClick={() => setShowAuth(true)}>
                <Lock size={14} /> Owner Login
              </button>
            )}
          </div>
          <div className="bots-grid">
            {state.bots.map((bot) => (
              <BotCard
                key={bot.id}
                bot={bot}
                busy={busyId === bot.id}
                canControl={canControl}
                onAction={handleBotAction}
                onRequireAuth={() => setShowAuth(true)}
              />
            ))}
          </div>
        </section>
      )}

      {activeTab === 'history' && (
        <TradeLedger trades={state.trades} bots={state.bots} />
      )}

      <footer className="footer-note">
        KingsBull PaperDesk · Virtual money tested against real Coinbase Exchange bid/ask rates with
        realistic fees, stop-loss &amp; take-profit rules.
      </footer>

      {showAuth && (
        <AuthModal onClose={() => setShowAuth(false)} onSignIn={handleSignIn} />
      )}

      {showCreate && canControl && (
        <CreateBotModal onClose={() => setShowCreate(false)} onCreate={handleCreateBot} />
      )}

      {showSupabase && (
        <SupabaseModal
          mode={state.connectionMode}
          initialConfig={supaCfg}
          onClose={() => setShowSupabase(false)}
          onSave={handleSaveSupabase}
          onDisconnect={handleDisconnectSupabase}
        />
      )}
    </div>
  );
}
