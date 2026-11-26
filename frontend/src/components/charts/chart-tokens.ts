export const chartColors = {
  brand: "#2f6bff",
  brandLight: "#5b82e6",
  brandFaint: "#bfd2ff",
  accent: "#887451",
  slate: "#77776e",
  grid: "#eee8dc",
  axis: "#6b6b62",
  tooltipBorder: "#d8cbb3",
  ink: "#1e1e1c",
} as const;

export const bandColors = [
  chartColors.brand,
  chartColors.brandLight,
  chartColors.accent,
  chartColors.slate,
] as const;
