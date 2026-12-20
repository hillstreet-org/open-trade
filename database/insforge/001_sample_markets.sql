BEGIN;

CREATE TABLE IF NOT EXISTS public.open_trade_sample_markets (
    base_asset text NOT NULL,
    quote_asset text NOT NULL,
    PRIMARY KEY (base_asset, quote_asset),
    CHECK (base_asset <> quote_asset)
);

ALTER TABLE public.open_trade_sample_markets ENABLE ROW LEVEL SECURITY;

INSERT INTO public.open_trade_sample_markets (base_asset, quote_asset)
VALUES ('BTC', 'USDT'), ('ETH', 'USDT')
ON CONFLICT (base_asset, quote_asset) DO NOTHING;

COMMIT;
