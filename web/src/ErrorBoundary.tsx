import { Component, type ReactNode } from "react";

/** Shows a way out when a screen breaks. Without this, React leaves an empty page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="center" role="alert">
        <h1>This page stopped working</h1>
        <p className="muted">Your data is safe. Load the page again to continue.</p>
        <p>
          <button className="primary" onClick={() => window.location.reload()}>
            Load again
          </button>
        </p>
      </div>
    );
  }
}
