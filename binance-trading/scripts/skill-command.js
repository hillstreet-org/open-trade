#!/usr/bin/env node
/**
 * Binance Trading — Skill Command Interface
 * 
 * This script provides a JSON-based interface for OpenClaw AI agents to
 * invoke Binance trading operations through the skill. Each invocation
 * reads a JSON action from stdin or command-line args and outputs JSON
 * to stdout.
 * 
 * Usage:
 *   node scripts/skill-command.js <action> [json-args]
 *   echo '{"action":"getStatus"}' | node scripts/skill-command.js
 */

const BinanceTradingIntegration = require('../src/core/index');

async function main() {
  const action = process.argv[2];
  let args = {};

  // Parse JSON args from argv[3] or stdin
  if (process.argv[3]) {
    try {
      args = JSON.parse(process.argv[3]);
    } catch (e) {
      console.error(JSON.stringify({ error: 'Invalid JSON args', detail: e.message }));
      process.exit(1);
    }
  }

  // Read from stdin if no argv args
  if (!action && !process.argv[3]) {
    let stdin = '';
    process.stdin.on('data', chunk => stdin += chunk);
    process.stdin.on('end', async () => {
      try {
        const parsed = stdin ? JSON.parse(stdin) : {};
        await run(parsed.action || '', parsed);
      } catch (e) {
        console.error(JSON.stringify({ error: 'Invalid stdin JSON', detail: e.message }));
        process.exit(1);
      }
    });
    return;
  }

  await run(action, args);
}

async function run(action, args) {
  const integration = new BinanceTradingIntegration({
    mode: process.env.BINANCE_MODE || 'testnet',
    apiKey: process.env.BINANCE_API_KEY,
    apiSecret: process.env.BINANCE_API_SECRET,
  });

  try {
    await integration.initialize();

    let result;

    switch (action) {
      case 'getStatus':
        result = await integration.getStatus();
        break;
      case 'getBalances':
        result = await integration.balanceSync.fetchOnce();
        break;
      case 'getTradeLimits':
        result = integration.tradeLimits.getStatus();
        break;
      case 'getFeatures':
        result = integration.featureToggle.getAllStates();
        break;
      case 'setFeature':
        result = await integration.setFeature(args.featureName, args.requested);
        break;
      case 'setTradeLimit':
        result = integration.tradeLimits.updateLimit(args.key, args.value);
        break;
      case 'placeOrder':
        result = await integration.orderService.placeOrder({
          symbol: args.symbol,
          side: args.side,
          type: args.type,
          quantityUsdt: args.quantityUsdt,
          quantity: args.quantity,
          price: args.price,
        });
        break;
      case 'cancelOrder':
        result = await integration.orderService.cancelOrder(args.symbol, args.orderId);
        break;
      case 'getOrderStatus':
        result = await integration.orderService.getOrderStatus(args.symbol, args.orderId);
        break;
      case 'getOpenOrders':
        result = await integration.orderService.getOpenOrders(args.symbol);
        break;
      case 'getAuditLog':
        result = integration.getAuditLog(args.limit || 50);
        break;
      case 'checkEarnPermissions':
        result = await integration.earnService.checkPermissions();
        break;
      case 'enableAutoStake':
        result = await integration.earnService.enableAutoStake({
          asset: args.asset,
          amount: args.amount,
          productId: args.productId,
        });
        break;
      case 'enableAutoSubscribe':
        result = await integration.earnService.enableAutoSubscribe({
          productId: args.productId,
          amount: args.amount,
        });
        break;
      case 'claimRewards':
        result = await integration.earnService.claimRewards(args.productId);
        break;
      case 'init':
        result = { mode: integration.mode, testnet: integration.binance.isTestnet(), initialized: true };
        break;
      default:
        console.error(JSON.stringify({ error: `Unknown action: ${action}` }));
        integration.stopServices();
        process.exit(1);
        return;
    }

    console.error(JSON.stringify({ status: 'ok', action, result }));
    integration.stopServices();
  } catch (err) {
    console.error(JSON.stringify({ status: 'error', action, error: err.message }));
    integration.stopServices();
    process.exit(1);
  }
}

main();