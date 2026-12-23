import { FormEvent, useState } from 'react';
import { Database, X } from 'lucide-react';
import { ConnectionMode, SupabaseRuntimeConfig } from '../types';

interface Props {
  mode: ConnectionMode;
  initialConfig: SupabaseRuntimeConfig;
  onClose: () => void;
  onSave: (cfg: SupabaseRuntimeConfig) => void;
  onDisconnect: () => void;
}

export function SupabaseModal({ mode, initialConfig, onClose, onSave, onDisconnect }: Props) {
  const [url, setUrl] = useState(initialConfig.url);
  const [anonKey, setAnonKey] = useState(initialConfig.anonKey);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    onSave({ url: url.trim(), anonKey: anonKey.trim() });
    onClose();
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Database size={18} color="#3ecf8e" />
            Supabase Free Sync
          </h2>
          <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Close">
            <X size={15} />
          </button>
        </div>

        <div className="banner info">
          <span>
            Current mode:{' '}
            <strong>{mode === 'supabase' ? 'Supabase Free (Realtime)' : 'Local SQLite Engine'}</strong>
          </span>
        </div>

        <div style={{ fontSize: '0.82rem', color: '#94a3b8', lineHeight: 1.5 }}>
          <strong style={{ color: '#f1f5f9' }}>3-step Supabase Free setup:</strong>
          <ol style={{ margin: '6px 0 0', paddingLeft: 18 }}>
            <li>
              Create a free project at <strong>supabase.com</strong> and run{' '}
              <code className="mono">supabase/schema.sql</code> in the SQL Editor.
            </li>
            <li>
              Add <code className="mono">SUPABASE_URL</code> and{' '}
              <code className="mono">SUPABASE_SECRET_KEY</code> (<code className="mono">sb_secret_...</code>)
              to root <code className="mono">.env</code> and restart{' '}
              <code className="mono">python3 -m bot.server</code>.
            </li>
            <li>
              Paste your <strong>Project URL</strong> and <strong>Publishable / Anon key</strong> below to
              stream live trades to your installed PWA from anywhere:
            </li>
          </ol>
        </div>

        <form onSubmit={handleSubmit} className="form-grid">
          <div className="field full">
            <label>Supabase Project URL</label>
            <input
              type="url"
              placeholder="https://your-project-id.supabase.co"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              required
            />
          </div>

          <div className="field full">
            <label>Supabase Publishable / Anon Key (safe for PWA)</label>
            <input
              type="text"
              placeholder="sb_publishable_... or eyJhbGciOi..."
              value={anonKey}
              onChange={(e) => setAnonKey(e.target.value)}
              required
            />
          </div>

          <div className="field full" style={{ flexDirection: 'row', justifyContent: 'space-between', gap: 8 }}>
            {mode === 'supabase' ? (
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => {
                  onDisconnect();
                  onClose();
                }}
              >
                Use Local Mode
              </button>
            ) : (
              <span />
            )}
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="button" className="btn" onClick={onClose}>
                Cancel
              </button>
              <button type="submit" className="btn btn-primary">
                Connect Supabase
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
