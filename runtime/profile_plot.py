"""Backward-compatible entry point re-exporting BeamWeft's SVG/PNG optical visualizers."""

from visualizer import (
    render_chain_layout,
    render_chain_profile,
    render_intensity_2d,
    render_optical_layout,
    render_overview_png,
    render_profile,
    render_scan_1d,
    render_scan_2d,
    render_study_chart,
    wavelength_color,
)

__all__ = [
    "render_chain_layout",
    "render_chain_profile",
    "render_intensity_2d",
    "render_optical_layout",
    "render_overview_png",
    "render_profile",
    "render_scan_1d",
    "render_scan_2d",
    "render_study_chart",
    "wavelength_color",
]
