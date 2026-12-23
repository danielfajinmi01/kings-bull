import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  Database,
  Download,
  Plus,
  RefreshCw,
} from 'lucide-react';
import {
  AppState,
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
import { EquityChart } from './components/EquityChart';
import { BotCard } from './components/BotCard';
import { TradeLedger } from './components/TradeLedger';
import { CreateBotModal } from './components/CreateBotModal';
import { SupabaseModal } from './components/SupabaseModal';

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
}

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

  const [busyId, setBusyId] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [showSupabase, setShowSupabase] = useState(false);
  const [installEvent, setInstallEvent] = useState<BeforeInstallPromptEvent | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const notify = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => {
      setToast((prev) => (prev === msg ? null : prev));
    }, 3500);
  }, []);

  const refresh = useCallback(
    async (triggerTick = false) => {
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
      } catch (err) {
        setState((prev) => ({
          ...prev,
          connectionMode: client.mode,
          connected: false,
          error: err instanceof Error ? err.message : 'Unable to reach paper bot engine',
        }));
      } finally {
        setRefreshing(false);
      }
    },
    [client]
  );

  useEffect(() => {
    void refresh();
    const unsub = client.subscribeRealtime(() => {
      void refresh();
    });
    const pollMs = client.mode === 'supabase' ? 15000 : 4000;
    const interval = window.setInterval(() => {
      void refresh();
    }, pollMs);

    return () => {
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

  const handleInstall = async () => {
    if (!installEvent) return;
    await installEvent.prompt();
    await installEvent.userChoice;
    setInstallEvent(null);
  };

  const handleBotAction = async (
    botId: string,
    action: 'pause' | 'resume' | 'reset' | 'delete'
  ) => {
    setBusyId(botId);
    try {
      await client.sendBotAction(botId, action);
      notify(
        client.mode === 'supabase'
          ? `Queued "${action}" command via Supabase — bot runner applies within 10s.`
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
        ? 'Queued new paper bot via Supabase!'
        : `Launched "${input.name}" on ${input.product}!`
    );
    await refresh();
  };

  const handleSaveSupabase = (cfg: SupabaseRuntimeConfig) => {
    saveSupabaseConfig(cfg);
    setSupaCfg(cfg);
    notify('Connected PWA to Supabase Free Realtime!');
  };

  const handleDisconnectSupabase = () => {
    clearSupabaseConfig();
    setSupaCfg({ url: '', anonKey: '' });
    notify('Switched back to Local SQLite engine.');
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-logo">
            <Activity size={20} />
          </div>
          <div>
            <h1>
              PaperDesk
              <span className="paper-pill">Dummy Money Only</span>
            </h1>
            <p className="brand-sub">
              Live Coinbase market rates · 24/7 rule-based paper strategies
            </p>
          </div>
        </div>

        <div className="topbar-actions">
          <span className={`status-chip ${state.connected ? 'online' : 'offline'}`}>
            <span className={`pulse-dot ${state.connected ? '' : 'off'}`} />
            {state.connected
              ? state.connectionMode === 'supabase'
                ? 'Supabase Realtime'
                : 'Local Live Engine'
              : 'Disconnected'}
            {state.lastUpdatedAt && (
              <span className="mono muted">· {formatRelativeTime(state.lastUpdatedAt)}</span>
            )}
          </span>

          {installEvent && (
            <button type="button" className="btn" onClick={handleInstall}>
              <Download size={14} /> Install PWA
            </button>
          )}

          <button
            type="button"
            className="btn btn-supabase"
            onClick={() => setShowSupabase(true)}
          >
            <Database size={14} />
            {state.connectionMode === 'supabase' ? 'Supabase Connected' : 'Connect Supabase'}
          </button>

          <button
            type="button"
            className="btn"
            disabled={refreshing}
            onClick={() => void refresh(true)}
            title="Fetch live rates now"
          >
            <RefreshCw size={14} />
            Refresh
          </button>

          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setShowCreate(true)}
          >
            <Plus size={15} /> New Bot
          </button>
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

      <TickerStrip ticks={state.ticks} />

      <PortfolioStats bots={state.bots} />

      <EquityChart bots={state.bots} snapshots={state.snapshots} />

      <section>
        <div className="panel-header" style={{ marginBottom: 10 }}>
          <div>
            <h2 className="panel-title">Paper Trading Bots ({state.bots.length})</h2>
            <p className="panel-sub">
              Compare strategies side-by-side on real prices before risking a dollar of real money.
            </p>
          </div>
        </div>
        <div className="bots-grid">
          {state.bots.map((bot) => (
            <BotCard
              key={bot.id}
              bot={bot}
              busy={busyId === bot.id}
              onAction={handleBotAction}
            />
          ))}
        </div>
      </section>

      <TradeLedger trades={state.trades} bots={state.bots} />

      <footer className="footer-note">
        PaperDesk simulates virtual wallets against public Coinbase Exchange bid/ask rates with
        realistic fees, slippage, stop-loss, take-profit, and daily loss circuit breakers. Zero real
        funds or exchange API keys are used.
      </footer>

      {showCreate && (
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
