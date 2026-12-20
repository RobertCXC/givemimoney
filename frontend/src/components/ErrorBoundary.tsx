import React from 'react';
import { AlertCircle, RotateCcw } from 'lucide-react';

interface ErrorBoundaryProps {
  children: React.ReactNode;
}

interface ErrorBoundaryState {
  error: Error | null;
}

export class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    console.error('Uncaught UI error:', error, info.componentStack);
  }

  private handleReload = () => {
    window.location.reload();
  };

  private handleReset = () => {
    this.setState({ error: null });
  };

  render() {
    const { error } = this.state;
    if (!error) {
      return this.props.children;
    }

    return (
      <div className="min-h-screen bg-canvas text-ink flex items-center justify-center p-6">
        <div className="w-full max-w-md rounded-xl bg-surface shadow-card p-6 space-y-4">
          <div className="flex items-start gap-3">
            <span className="w-8 h-8 rounded-full bg-crimson-bg text-crimson flex items-center justify-center shrink-0">
              <AlertCircle className="w-4 h-4" />
            </span>
            <div className="space-y-1 min-w-0">
              <h1 className="text-sm font-semibold text-ink">页面渲染出现异常</h1>
              <p className="text-xs text-ink-secondary leading-relaxed">
                应用在渲染或切换视图时遇到异常，已拦截以避免整个页面白屏。你可以尝试恢复或刷新页面。
              </p>
            </div>
          </div>

          <div className="rounded-lg bg-canvas px-3 py-2 text-[11px] font-mono text-ink-secondary break-all">
            {error.name}: {error.message}
          </div>

          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={this.handleReset}
              className="h-8 px-3 rounded-lg text-xs font-medium bg-surface hover:bg-row-hover text-ink-secondary hover:text-ink border border-control cursor-pointer"
            >
              尝试恢复
            </button>
            <button
              type="button"
              onClick={this.handleReload}
              className="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-lg text-xs font-semibold bg-brand hover:bg-brand-hover text-white cursor-pointer"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              刷新页面
            </button>
          </div>
        </div>
      </div>
    );
  }
}
