import { describe, expect, it } from "vitest";

import { buildSparklinePoints, formatUsd, getMarketPreview } from "./market-preview";

describe("buildSparklinePoints", () => {
  it("maps closes into the viewBox", () => {
    const pts = buildSparklinePoints([10, 20, 15], 260, 64);
    expect(pts).toHaveLength(3);
    expect(pts[0].x).toBe(0);
    expect(pts[2].x).toBe(260);
    // middle close is the max -> topmost (smallest y)
    expect(pts[1].y).toBeLessThan(pts[0].y);
  });

  it("handles flat and empty series", () => {
    expect(buildSparklinePoints([], 260, 64)).toEqual([]);
    const flat = buildSparklinePoints([5, 5], 260, 64);
    expect(flat[0].y).toBe(flat[1].y);
  });
});

describe("formatUsd", () => {
  it("formats with grouping and 2 decimals", () => {
    expect(formatUsd("67123.456")).toBe("$67,123.46");
    expect(formatUsd("0.5")).toBe("$0.50");
    expect(formatUsd("not-a-number")).toBe("—");
  });
});

describe("getMarketPreview", () => {
  it("falls back cleanly when the public API is unreachable", async () => {
    const preview = await getMarketPreview(async () => {
      throw new Error("offline");
    });
    expect(preview.source).toBe("unavailable");
    expect(preview.symbols).toEqual([]);
    expect(preview.btcClose).toEqual([]);
  });

  it("parses public ticker + klines responses", async () => {
    const fakeFetch = async (url: string) =>
      url.includes("klines")
        ? { ok: true, json: async () => [[0, "1", "1", "1", "100", "1"], [0, "1", "1", "1", "120", "1"]] }
        : {
            ok: true,
            json: async () => [
              { symbol: "BTCUSDT", lastPrice: "67123.45", priceChangePercent: "-1.234" },
              { symbol: "ETHUSDT", lastPrice: "3123.4", priceChangePercent: "2.5" },
            ],
          };
    const preview = await getMarketPreview(fakeFetch as never);
    expect(preview.source).toBe("binance-public");
    expect(preview.symbols[0]).toMatchObject({ symbol: "BTCUSDT", price: "$67,123.45" });
    expect(preview.btcClose).toEqual([100, 120]);
  });
});
