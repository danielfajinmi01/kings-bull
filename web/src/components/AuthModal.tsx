import { FormEvent, useState } from 'react';
import { Lock, ShieldCheck, X } from 'lucide-react';

interface Props {
  onClose: () => void;
  onSignIn: (email: string, password: string, remember60Days: boolean) => Promise<void>;
}

export function AuthModal({ onClose, onSignIn }: Props) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [remember60Days, setRemember60Days] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await onSignIn(email.trim(), password, remember60Days);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign-in failed');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" style={{ maxWidth: 430 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ShieldCheck size={18} color="#f0b90b" />
            Owner Login
          </h2>
          <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Close">
            <X size={15} />
          </button>
        </div>

        <p className="panel-sub" style={{ margin: 0 }}>
          Sign in with your Supabase owner account to unlock{' '}
          <strong>Pause, Resume, Reset, Delete,</strong> and <strong>New Bot</strong> controls.
          Visitors without login can only view live stats.
        </p>

        {error && <div className="banner">{error}</div>}

        <form onSubmit={handleSubmit} className="form-grid">
          <div className="field full">
            <label htmlFor="owner-email">Owner Email</label>
            <input
              id="owner-email"
              type="email"
              autoComplete="email"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>

          <div className="field full">
            <label htmlFor="owner-password">Password</label>
            <input
              id="owner-password"
              type="password"
              autoComplete="current-password"
              placeholder="••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>

          <div className="field full">
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={remember60Days}
                onChange={(e) => setRemember60Days(e.target.checked)}
              />
              <span>
                <strong>Remember this device for 60 days</strong>
                <span className="checkbox-hint">
                  Stays signed in on this browser/PWA with automatic session refresh for 60 days.
                </span>
              </span>
            </label>
          </div>

          <div className="field full" style={{ flexDirection: 'row', justifyContent: 'flex-end', gap: 8 }}>
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-gold" disabled={submitting}>
              <Lock size={14} />
              {submitting ? 'Signing in...' : 'Unlock Controls'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
