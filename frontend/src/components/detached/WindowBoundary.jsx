/** A window whose body fails (its code did not load) says so in the window: the console and the other windows stay. */
import { Component } from 'react'

export class WindowBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() { return { failed: true } }

  componentDidCatch(error) { console.error('Detached window:', error) }

  render() { return this.state.failed ? this.props.fallback : this.props.children }
}

export default WindowBoundary
