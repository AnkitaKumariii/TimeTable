import React, { useState } from 'react';
import toast from 'react-hot-toast';
import { changePassword } from '../../api';
import { errorMessage } from '../../lib/errors';

const MIN_LENGTH = 8;

export function PasswordPage() {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [repeat, setRepeat] = useState('');
  const [saving, setSaving] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (next !== repeat) {
      toast.error('The new passwords do not match.');
      return;
    }
    setSaving(true);
    try {
      const token = await changePassword(current, next);
      localStorage.setItem('nitatime_token', token.access_token);
      setCurrent(''); setNext(''); setRepeat('');
      toast.success('Password changed. Other devices are signed out.');
    } catch (err: unknown) {
      toast.error(errorMessage(err, 'Failed to change password'));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div>
      <h2 className="text-lg font-semibold text-slate-800">Password</h2>
      <p className="text-sm text-slate-500 mb-5">Changing it signs you out on every other device.</p>
      <form onSubmit={handleSubmit} className="space-y-4 max-w-sm">
        <div>
          <label htmlFor="current-password" className="label">Current password</label>
          <input id="current-password" type="password" autoComplete="current-password" className="input" value={current} onChange={(e) => setCurrent(e.target.value)} />
        </div>
        <div>
          <label htmlFor="new-password" className="label">New password (at least {MIN_LENGTH} characters)</label>
          <input id="new-password" type="password" autoComplete="new-password" className="input" value={next} onChange={(e) => setNext(e.target.value)} maxLength={72} />
        </div>
        <div>
          <label htmlFor="repeat-password" className="label">Repeat new password</label>
          <input id="repeat-password" type="password" autoComplete="new-password" className="input" value={repeat} onChange={(e) => setRepeat(e.target.value)} maxLength={72} />
        </div>
        <button type="submit" className="btn btn-primary" disabled={saving || !current || next.length < MIN_LENGTH || !repeat}>
          {saving ? 'Saving…' : 'Change password'}
        </button>
      </form>
    </div>
  );
}
