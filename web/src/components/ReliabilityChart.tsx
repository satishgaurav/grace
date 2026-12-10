import { LineChart } from "echarts/charts";
import { GridComponent, MarkLineComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { SVGRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";
import { useResolvedTheme } from "../hooks";

echarts.use([LineChart, GridComponent, TooltipComponent, MarkLineComponent, SVGRenderer]);

/** An R(t) curve ([hours, R] points), with the mission time marked. */
export function ReliabilityChart({
  curve,
  missionH,
  missionLabel,
}: {
  curve?: [number, number][];
  missionH?: number;
  missionLabel?: string;
}) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);

  const theme = useResolvedTheme();

  useEffect(() => {
    if (!el.current) return;
    const c = echarts.init(el.current, theme === "dark" ? "dark" : undefined, { renderer: "svg" });
    chart.current = c;
    const ro = new ResizeObserver(() => c.resize());
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      c.dispose();
      chart.current = null;
    };
  }, [theme]);

  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    c.setOption(
      {
        animation: false,
        backgroundColor: "transparent",
        grid: { left: 48, right: 24, top: 28, bottom: 40 },
        tooltip: {
          trigger: "axis",
          valueFormatter: (v: unknown) => `${Number(v).toFixed(3)} %`,
        },
        xAxis: {
          type: "value",
          name: "hours",
          nameLocation: "middle",
          nameGap: 24,
          splitNumber: 4,
          axisLabel: {
            hideOverlap: true,
            formatter: (v: number) =>
              v >= 1e6 ? `${v / 1e6}M` : v >= 1e3 ? `${v / 1e3}k` : String(v),
          },
        },
        yAxis: { type: "value", min: 0, max: 100, name: "R(t) %" },
        series: [
          {
            type: "line",
            showSymbol: false,
            data: (curve ?? []).map(([t, r]) => [t, r * 100]),
            lineStyle: { width: 2, color: "#2563eb" },
            markLine:
              missionH !== undefined
                ? {
                    symbol: "none",
                    label: {
                      formatter: `mission ${missionLabel ?? ""}`,
                      fontSize: 10,
                      position: "insideEndBottom",
                    },
                    lineStyle: { type: "dashed", color: "#64748b" },
                    data: [{ xAxis: missionH }],
                  }
                : undefined,
          },
        ],
      },
      true,
    );
  }, [curve, missionH, missionLabel, theme]);

  return <div ref={el} className="h-full min-h-40 w-full" />;
}
