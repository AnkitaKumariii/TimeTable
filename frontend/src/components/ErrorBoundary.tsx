import { Component, type ErrorInfo, type ReactNode } from 'react';

/** Shows a way back instead of a blank page when something unexpected breaks. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(error, info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="min-h-screen flex items-center justify-center p-4">
        <div className="card p-8 text-center max-w-sm">
          <h1 className="text-lg font-semibold text-slate-800">Something went wrong</h1>
          <p className="text-sm text-slate-500 mt-2 mb-5">Your saved timetable is not affected.</p>
          <button className="btn btn-primary" onClick={() => window.location.reload()}>Reload</button>
        </div>
      </div>
    );
  }
}
