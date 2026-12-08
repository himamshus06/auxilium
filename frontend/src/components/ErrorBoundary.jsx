import { Component } from "react";

export default class ErrorBoundary extends Component {
  state = { error: null };

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error) {
    console.error("Admin dashboard failed to render", error);
  }

  retry = () => {
    this.setState({ error: null });
    this.props.onRetry?.();
  };

  render() {
    if (!this.state.error) return this.props.children;
    return <main className="auth-page" role="alert">
      <section className="auth-panel">
        <p className="eyebrow">AUXILIUM</p>
        <h1>Administrator dashboard unavailable</h1>
        <p className="auth-intro">The dashboard encountered an unexpected error. Your session and moderation data are still protected.</p>
        <p className="form-error">{this.state.error.message || "The dashboard could not be rendered."}</p>
        <div className="profile-actions">
          <button className="primary-button" type="button" onClick={this.retry}>Try again</button>
          <button className="text-button" type="button" onClick={this.props.onClose}>Back to map</button>
        </div>
      </section>
    </main>;
  }
}
