"""
Signals chart renderer for generating PNG output.

This module provides functions to render signals_chart_latest.png
from DataFrame and signal envelope data using matplotlib.
"""

from pathlib import Path
from typing import Dict, Any
import pandas as pd


def render_signals_chart(*, df: pd.DataFrame, envelope: Dict[str, Any], out_path: Path) -> Path:
    """
    Render signals chart as PNG.
    
    Args:
        df: OHLCV DataFrame
        envelope: Signal envelope dictionary
        out_path: Output PNG path
        
    Returns:
        Path to written PNG file
    """
    # Import matplotlib here to avoid dependency issues
    try:
        import matplotlib.pyplot as plt
        import matplotlib.dates as mdates
    except ImportError as e:
        raise ImportError("matplotlib is required for chart rendering") from e
    
    if df.empty:
        # Create empty chart
        fig, ax = plt.subplots(figsize=(12, 7))
        ax.text(0.5, 0.5, 'No data available', ha='center', va='center', transform=ax.transAxes)
        ax.set_title('No Data')
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out_path, dpi=100, bbox_inches='tight')
        plt.close(fig)
        return out_path
    
    # Prepare data
    plot_df = df.copy()
    
    # Determine time column
    time_col = None
    if 'timestamp' in plot_df.columns:
        time_col = 'timestamp'
        plot_df['datetime'] = pd.to_datetime(plot_df['timestamp'], unit='ms', utc=True)
    elif 'timestamp_utc' in plot_df.columns:
        time_col = 'timestamp_utc'
        plot_df['datetime'] = pd.to_datetime(plot_df['timestamp_utc'], utc=True)
    else:
        # Use index as time
        plot_df['datetime'] = pd.date_range(start='2020-01-01', periods=len(plot_df), freq='H')
    
    # Determine price column
    close_col = None
    for col in ['close', 'Close', 'CLOSE']:
        if col in plot_df.columns:
            close_col = col
            break
    
    if close_col is None:
        raise ValueError("No close price column found in DataFrame")
    
    # Create figure
    fig, ax = plt.subplots(figsize=(12, 7))
    
    # Plot close price
    ax.plot(plot_df['datetime'], plot_df[close_col], label='Close', color='blue', linewidth=1)
    
    # Extract levels from envelope
    levels = envelope.get('levels', {})
    signal_info = envelope.get('signal', {})
    
    # Plot entry level
    entry_level = levels.get('entry_level') or signal_info.get('entry')
    if entry_level is not None:
        ax.axhline(y=entry_level, color='green', linestyle='--', alpha=0.7, label=f'Entry: {entry_level:.2f}')
    
    # Plot stop level
    stop_level = levels.get('stop_level') or signal_info.get('stop')
    if stop_level is not None:
        ax.axhline(y=stop_level, color='red', linestyle='--', alpha=0.7, label=f'Stop: {stop_level:.2f}')
    
    # Plot Bollinger Bands if available
    bb_upper = levels.get('bb_upper')
    bb_lower = levels.get('bb_lower')
    if bb_upper is not None:
        ax.axhline(y=bb_upper, color='orange', linestyle=':', alpha=0.5, label=f'BB Upper: {bb_upper:.2f}')
    if bb_lower is not None:
        ax.axhline(y=bb_lower, color='orange', linestyle=':', alpha=0.5, label=f'BB Lower: {bb_lower:.2f}')
    
    # Plot range levels if available
    range_upper = levels.get('range_upper')
    range_lower = levels.get('range_lower')
    if range_upper is not None:
        ax.axhline(y=range_upper, color='purple', linestyle='-.', alpha=0.5, label=f'Range Upper: {range_upper:.2f}')
    if range_lower is not None:
        ax.axhline(y=range_lower, color='purple', linestyle='-.', alpha=0.5, label=f'Range Lower: {range_lower:.2f}')
    
    # Build title
    symbol = envelope.get('symbol', 'Unknown')
    timeframe = envelope.get('timeframe', 'Unknown')
    strategy_id = envelope.get('strategy', {}).get('id', 'Unknown')
    signal_side = signal_info.get('side', 'FLAT')
    confidence = signal_info.get('confidence', 0.0)
    
    title = f"{symbol} {timeframe} {strategy_id} signal={signal_side} conf={confidence:.2f}"
    ax.set_title(title)
    
    # Format axes
    ax.set_xlabel('Time')
    ax.set_ylabel('Price')
    ax.grid(True, alpha=0.3)
    
    # Format x-axis dates
    if time_col:
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%m-%d %H:%M'))
        ax.xaxis.set_major_locator(mdates.HourLocator(interval=max(1, len(plot_df) // 10)))
        plt.setp(ax.xaxis.get_majorticklabels(), rotation=45)
    
    # Add legend if we have levels
    handles, labels = ax.get_legend_handles_labels()
    if len(handles) > 1:  # More than just the close line
        ax.legend(loc='upper left', fontsize='small')
    
    # Save chart
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=100, bbox_inches='tight')
    plt.close(fig)
    
    return out_path