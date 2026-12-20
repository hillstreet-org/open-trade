#!/usr/bin/env node
/**
 * Binance Trading Integration — CLI (Professional Edition)
 * 
 * Supports ALL Binance markets: Spot, Futures, Options, Margin,
 * Portfolio Margin, Algo Trading, Copy Trading, Staking, Earn,
 * Crypto Loan, VIP Loan, Binance Pay, Web3, Agentic Wallet,
 * Prediction Trading, and more.
 * 
 * Commands:
 *   status                    Show full system status
 *   balances                  Fetch realtime Binance balances
 *   limits                    Show trade limits and current usage
 *   features                  Show all feature toggle states
 *   toggle <name> <on|off>    Enable/disable a feature
 *   set-limit <key> <value>   Update a trade limit
 *   order                     Place a spot order
 *   futures-order             Place a futures order
 *   options-order             Place an options order
 *   margin-order              Place a margin order
 *   pm-order                  Place a portfolio margin order
 *   cancel <symbol> <orderId> Cancel an open order
 *   order-status <symbol> <orderId>  Get order status
 *   open-orders [symbol]      Get open orders
 *   earn-perms                Check Binance earn/staking permissions
 *   futures-perms             Check futures permissions
 *   margin-perms              Check margin permissions
 *   options-perms             Check options permissions
 *   all-perms                 Check all market permissions
 *   stake                     Stake an asset
 *   unstake <stakeId>         Unstake an asset
 *   subscribe                 Subscribe to earn product
 *   redeem <subId>            Redeearn subscription
 *   borrow-crypto             Borrow crypto (loan)
 *   repay-loan <loanId> <amount> Repay a loan
 *   pay                       Send Binance Pay payment
 *   connect-web3              Connect Web3 wallet
 *   create-agent-wallet       Create agentic wallet
 *   place-prediction          Place prediction trade
 *   init                      Initialize and verify Binance connection
 *   audit [limit]             Show recent audit log entries
 *   dashboard                 Show dashboard HTML file path
 *   server                    Start the HTTP server
 */

const BinanceTradingIntegration = require('./core/index');

function printHelp() {
  console.log('Binance Trading CLI — Professional Edition');
  console.log('============================================');
  console.log('');
  console.log('Core Commands:');
  console.log('  status                    Show full system status');
  console.log('  balances                  Fetch realtime Binance balances');
  console.log('  limits                    Show trade limits and current usage');
  console.log('  features                  Show all feature toggle states');
  console.log('  toggle <name> <on|off>    Enable/disable a feature');
  console.log('  set-limit <key> <value>   Update a trade limit');
  console.log('');
  console.log('Spot Trading:');
  console.log('  order <symbol> <side> <type> [qtyUsdt] [qty] [price]  Place spot order');
  console.log('  cancel <symbol> <orderId>  Cancel an open order');
  console.log('  order-status <symbol> <orderId>  Get order status');
  console.log('  open-orders [symbol]      Get open orders');
  console.log('');
  console.log('Futures Trading (USDS-M & COIN-M):');
  console.log('  futures-order <symbol> <side> <type> [qty] [price] [lev] [marketType]  Place futures order');
  console.log('  futures-perms             Check futures permissions');
  console.log('');
  console.log('Options Trading:');
  console.log('  options-order <symbol> <side> <type> [qty] [price] [strike] [expiry] [optType]  Place options order');
  console.log('  options-perms             Check options permissions');
  console.log('');
  console.log('Margin Trading:');
  console.log('  margin-order <symbol> <side> <type> [qty] [price] [marginType] [marginRatio]  Place margin order');
  console.log('  margin-perms              Check margin permissions');
  console.log('  borrow <asset> <amount>   Borrow asset (margin loan)');
  console.log('  repay-loan <loanId> <amount>  Repay margin loan');
  console.log('');
  console.log('Portfolio Margin:');
  console.log('  pm-order <symbol> <side> <type> [qty] [price] [marginType]  Place portfolio margin order');
  console.log('');
  console.log('Algo Trading:');
  console.log('  algo-order <symbol> <side> <type> [qty] [price] [algoType]  Place algo order');
  console.log('  algo-cancel <orderId>     Cancel algo order');
  console.log('');
  console.log('Copy Trading:');
  console.log('  copy-trader <traderId> <amount> [ratio] [maxAmount] [sl] [tp]  Copy a trader');
  console.log('  copy-stop <copyId>        Stop copy trading');
  console.log('');
  console.log('Staking:');
  console.log('  stake <asset> <amount> [productId] [lockPeriod] [apr]  Stake an asset');
  console.log('  unstake <stakeId>         Unstake an asset');
  console.log('');
  console.log('Simple Earn:');
  console.log('  subscribe <productId> <asset> <amount> [type] [duration] [apr]  Subscribe to earn');
  console.log('  redeem <subId>            Redeem earn subscription');
  console.log('');
  console.log('Crypto Loan:');
  console.log('  borrow-crypto <borrowAsset> <borrowAmt> <collateralAsset> <collateralAmt> [term] [rate]  Borrow crypto');
  console.log('  repay-loan <loanId> <amount>  Repay crypto loan');
  console.log('');
  console.log('VIP Loan:');
  console.log('  vip-loan <borrowAsset> <borrowAmt> <collateralAsset> <collateralAmt> [term] [rate] [vipLevel]  VIP loan');
  console.log('  repay-vip-loan <loanId> <amount>  Repay VIP loan');
  console.log('');
  console.log('Binance Pay:');
  console.log('  pay <payerId> <payeeId> <amount> <currency> [memo]  Send Binance Pay payment');
  console.log('');
  console.log('Web3 & Agentic Wallet:');
  console.log('  connect-web3 <walletAddress> <chainId> [network]  Connect Web3 wallet');
  console.log('  register-dapp <name> <url> [desc] [category]  Register Web3 DApp');
  console.log('  create-agent-wallet <agentId> [network] [perms]  Create agentic wallet');
  console.log('  create-agent-session <agentId> <walletId> [caps] [maxTrade]  Create agent session');
  console.log('');
  console.log('Prediction Trading:');
  console.log('  predict <symbol> <direction> <amount> [duration] [entryPrice]  Place prediction trade');
  console.log('  resolve-pred <predId> <resultPrice>  Resolve prediction trade');
  console.log('');
  console.log('System:');
  console.log('  all-perms                 Check all market permissions');
  console.log('  init                      Initialize and verify Binance connection');
  console.log('  audit [limit]             Show recent audit log entries');
  console.log('  dashboard                 Show dashboard HTML file path');
  console.log('  server                    Start the HTTP server');
  console.log('');
  console.log('Set BINANCE_API_KEY and BINANCE_API_SECRET env vars.');
  console.log('Set BINANCE_MODE=live for live trading (testnet default).');
}

async function main() {
  const command = process.argv[2];

  if (!command || command === '--help' || command === '-h') {
    printHelp();
    return;
  }

  const integration = new BinanceTradingIntegration({
    mode: process.env.BINANCE_MODE || 'testnet',
    apiKey: process.env.BINANCE_API_KEY,
    apiSecret: process.env.BINANCE_API_SECRET,
  });

  try {
    await integration.initialize();

    switch (command) {
      case 'status': {
        const status = await integration.getStatus();
        console.log(JSON.stringify(status, null, 2));
        break;
      }
      case 'balances': {
        const balances = await integration.balanceSync.fetchOnce();
        console.log(JSON.stringify(balances, null, 2));
        break;
      }
      case 'limits': {
        console.log(JSON.stringify(integration.tradeLimits.getStatus(), null, 2));
        break;
      }
      case 'features': {
        console.log(JSON.stringify(integration.featureToggle.getAllStates(), null, 2));
        break;
      }
      case 'toggle': {
        const name = process.argv[3];
        const on = process.argv[4];
        if (!name) {
          console.error('Usage: node src/cli.js toggle <featureName> <on|off>');
          process.exit(1);
        }
        const requested = on === 'on' || on === '1' || on === 'true';
        const result = await integration.setFeature(name, requested);
        console.log(JSON.stringify(result, null, 2));
        break;
      }
      case 'set-limit': {
        const key = process.argv[3];
        const value = process.argv[4];
        if (!key || !value) {
          console.error('Usage: node src/cli.js set-limit <key> <value>');
          process.exit(1);
        }
        try {
          const result = integration.tradeLimits.updateLimit(key, value);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'order': {
        const symbol = process.argv[3];
        const side = process.argv[4];
        const type = process.argv[5];
        const quantityUsdt = process.argv[6];
        const quantity = process.argv[7];
        const price = process.argv[8];
        if (!symbol || !side || !type) {
          console.error('Usage: node src/cli.js order <symbol> <side> <type> [quantityUsdt] [quantity] [price]');
          process.exit(1);
        }
        const params = { symbol, side, type };
        if (quantityUsdt) params.quantityUsdt = quantityUsdt;
        if (quantity) params.quantity = quantity;
        if (price) params.price = price;
        try {
          const result = await integration.orderService.placeOrder(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Order error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'futures-order': {
        const symbol = process.argv[3];
        const side = process.argv[4];
        const type = process.argv[5];
        const quantity = process.argv[6];
        const price = process.argv[7];
        const leverage = process.argv[8];
        const marketType = process.argv[9] || 'usds';
        if (!symbol || !side || !type) {
          console.error('Usage: node src/cli.js futures-order <symbol> <side> <type> [quantity] [price] [leverage] [marketType]');
          process.exit(1);
        }
        const params = { symbol, side, type, quantity, price, leverage: leverage ? parseInt(leverage) : undefined, marketType };
        try {
          const result = await integration.futuresService.placeFuturesOrder(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Futures order error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'options-order': {
        const symbol = process.argv[3];
        const side = process.argv[4];
        const type = process.argv[5];
        const quantity = process.argv[6];
        const price = process.argv[7];
        const strikePrice = process.argv[8];
        const expiry = process.argv[9];
        const optionType = process.argv[10];
        if (!symbol || !side || !type) {
          console.error('Usage: node src/cli.js options-order <symbol> <side> <type> [qty] [price] [strikePrice] [expiry] [optionType]');
          process.exit(1);
        }
        const params = { symbol, side, type, quantity, price, strikePrice, expiry, optionType };
        try {
          const result = await integration.optionsService.placeOptionsOrder(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Options order error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'margin-order': {
        const symbol = process.argv[3];
        const side = process.argv[4];
        const type = process.argv[5];
        const quantity = process.argv[6];
        const price = process.argv[7];
        const marginType = process.argv[8] || 'ISOLATED';
        const marginRatio = process.argv[9];
        if (!symbol || !side || !type) {
          console.error('Usage: node src/cli.js margin-order <symbol> <side> <type> [qty] [price] [marginType] [marginRatio]');
          process.exit(1);
        }
        const params = { symbol, side, type, quantity, price, marginType, marginRatio: marginRatio ? parseFloat(marginRatio) : undefined };
        try {
          const result = await integration.marginService.placeMarginOrder(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Margin order error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'pm-order': {
        const symbol = process.argv[3];
        const side = process.argv[4];
        const type = process.argv[5];
        const quantity = process.argv[6];
        const price = process.argv[7];
        const marginType = process.argv[8] || 'PORTFOLIO_MARGIN';
        if (!symbol || !side || !type) {
          console.error('Usage: node src/cli.js pm-order <symbol> <side> <type> [qty] [price] [marginType]');
          process.exit(1);
        }
        const params = { symbol, side, type, quantity, price, marginType };
        try {
          const result = await integration.portfolioMarginService.placePortfolioMarginOrder(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Portfolio margin order error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'algo-order': {
        const symbol = process.argv[3];
        const side = process.argv[4];
        const type = process.argv[5];
        const quantity = process.argv[6];
        const price = process.argv[7];
        const algoType = process.argv[8] || 'TWAP';
        if (!symbol || !side || !type) {
          console.error('Usage: node src/cli.js algo-order <symbol> <side> <type> [qty] [price] [algoType]');
          process.exit(1);
        }
        const params = { symbol, side, type, quantity, price, algoType };
        try {
          const result = await integration.algoTradingService.createAlgoOrder(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Algo order error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'algo-cancel': {
        const orderId = process.argv[3];
        if (!orderId) {
          console.error('Usage: node src/cli.js algo-cancel <orderId>');
          process.exit(1);
        }
        try {
          const result = await integration.algoTradingService.cancelAlgoOrder(orderId);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Algo cancel error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'copy-trader': {
        const traderId = process.argv[3];
        const amount = process.argv[4];
        const ratio = process.argv[5];
        const maxAmount = process.argv[6];
        const stopLoss = process.argv[7];
        const takeProfit = process.argv[8];
        if (!traderId || !amount) {
          console.error('Usage: node src/cli.js copy-trader <traderId> <amount> [ratio] [maxAmount] [stopLoss] [takeProfit]');
          process.exit(1);
        }
        const params = { traderId, copyAmount: amount, copyRatio: ratio ? parseFloat(ratio) : undefined, maxCopyAmount: maxAmount ? parseFloat(maxAmount) : undefined, stopLoss: stopLoss ? parseFloat(stopLoss) : undefined, takeProfit: takeProfit ? parseFloat(takeProfit) : undefined };
        try {
          const result = await integration.copyTradingService.copyTrader(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Copy trade error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'copy-stop': {
        const copyId = process.argv[3];
        if (!copyId) {
          console.error('Usage: node src/cli.js copy-stop <copyId>');
          process.exit(1);
        }
        try {
          const result = await integration.copyTradingService.stopCopy(copyId);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Copy stop error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'stake': {
        const asset = process.argv[3];
        const amount = process.argv[4];
        const productId = process.argv[5];
        const lockPeriod = process.argv[6];
        const apr = process.argv[7];
        if (!asset || !amount) {
          console.error('Usage: node src/cli.js stake <asset> <amount> [productId] [lockPeriod] [apr]');
          process.exit(1);
        }
        const params = { asset, amount, productId, lockPeriod, apr: apr ? parseFloat(apr) : undefined };
        try {
          const result = await integration.stakingService.stakeAsset(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Stake error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'unstake': {
        const stakeId = process.argv[3];
        if (!stakeId) {
          console.error('Usage: node src/cli.js unstake <stakeId>');
          process.exit(1);
        }
        try {
          const result = await integration.stakingService.unstake(stakeId);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Unstake error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'subscribe': {
        const productId = process.argv[3];
        const asset = process.argv[4];
        const amount = process.argv[5];
        const productType = process.argv[6] || 'FLEXIBLE';
        const duration = process.argv[7];
        const apr = process.argv[8];
        if (!productId || !asset || !amount) {
          console.error('Usage: node src/cli.js subscribe <productId> <asset> <amount> [productType] [duration] [apr]');
          process.exit(1);
        }
        const params = { productId, asset, amount, productType, duration, apr: apr ? parseFloat(apr) : undefined };
        try {
          const result = await integration.simpleEarnService.subscribeProduct(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Subscribe error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'redeem': {
        const subId = process.argv[3];
        if (!subId) {
          console.error('Usage: node src/cli.js redeem <subId>');
          process.exit(1);
        }
        try {
          const result = await integration.simpleEarnService.redeem(subId);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Redeem error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'borrow-crypto': {
        const borrowAsset = process.argv[3];
        const borrowAmount = process.argv[4];
        const collateralAsset = process.argv[5];
        const collateralAmount = process.argv[6];
        const loanTerm = process.argv[7];
        const interestRate = process.argv[8];
        if (!borrowAsset || !borrowAmount || !collateralAsset || !collateralAmount) {
          console.error('Usage: node src/cli.js borrow-crypto <borrowAsset> <borrowAmt> <collateralAsset> <collateralAmt> [term] [rate]');
          process.exit(1);
        }
        const params = { borrowAsset, borrowAmount, collateralAsset, collateralAmount, loanTerm, interestRate: interestRate ? parseFloat(interestRate) : undefined };
        try {
          const result = await integration.cryptoLoanService.borrowCrypto(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Crypto loan error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'repay-loan': {
        const loanId = process.argv[3];
        const amount = process.argv[4];
        if (!loanId || !amount) {
          console.error('Usage: node src/cli.js repay-loan <loanId> <amount>');
          process.exit(1);
        }
        try {
          const result = await integration.cryptoLoanService.repayLoan(loanId, amount);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Repay loan error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'vip-loan': {
        const borrowAsset = process.argv[3];
        const borrowAmount = process.argv[4];
        const collateralAsset = process.argv[5];
        const collateralAmount = process.argv[6];
        const loanTerm = process.argv[7];
        const interestRate = process.argv[8];
        const vipLevel = process.argv[9];
        if (!borrowAsset || !borrowAmount || !collateralAsset || !collateralAmount) {
          console.error('Usage: node src/cli.js vip-loan <borrowAsset> <borrowAmt> <collateralAsset> <collateralAmt> [term] [rate] [vipLevel]');
          process.exit(1);
        }
        const params = { borrowAsset, borrowAmount, collateralAsset, collateralAmount, loanTerm, interestRate: interestRate ? parseFloat(interestRate) : undefined, vipLevel: vipLevel ? parseInt(vipLevel) : undefined };
        try {
          const result = await integration.vipLoanService.borrowVipLoan(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('VIP loan error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'repay-vip-loan': {
        const loanId = process.argv[3];
        const amount = process.argv[4];
        if (!loanId || !amount) {
          console.error('Usage: node src/cli.js repay-vip-loan <loanId> <amount>');
          process.exit(1);
        }
        try {
          const result = await integration.vipLoanService.repayVipLoan(loanId, amount);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Repay VIP loan error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'pay': {
        const payerId = process.argv[3];
        const payeeId = process.argv[4];
        const amount = process.argv[5];
        const currency = process.argv[6];
        const memo = process.argv[7];
        const paymentType = process.argv[8] || 'PAY';
        if (!payerId || !payeeId || !amount || !currency) {
          console.error('Usage: node src/cli.js pay <payerId> <payeeId> <amount> <currency> [memo] [paymentType]');
          process.exit(1);
        }
        const params = { payerId, payeeId, amount, currency, memo, paymentType };
        try {
          const result = await integration.binancePayService.createPayment(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Pay error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'connect-web3': {
        const walletAddress = process.argv[3];
        const chainId = process.argv[4];
        const network = process.argv[5];
        if (!walletAddress || !chainId) {
          console.error('Usage: node src/cli.js connect-web3 <walletAddress> <chainId> [network]');
          process.exit(1);
        }
        const params = { walletAddress, chainId, network };
        try {
          const result = await integration.web3Service.connectWallet(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Web3 connect error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'register-dapp': {
        const name = process.argv[3];
        const url = process.argv[4];
        const description = process.argv[5];
        const category = process.argv[6];
        if (!name || !url) {
          console.error('Usage: node src/cli.js register-dapp <name> <url> [description] [category]');
          process.exit(1);
        }
        const params = { name, url, description, category };
        try {
          const result = await integration.web3Service.registerDApp(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Register DApp error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'create-agent-wallet': {
        const agentId = process.argv[3];
        const network = process.argv[4] || 'BSC';
        const permissions = process.argv[5] || 'read,trade';
        if (!agentId) {
          console.error('Usage: node src/cli.js create-agent-wallet <agentId> [network] [permissions]');
          process.exit(1);
        }
        const params = { agentId, network, permissions: permissions.split(',') };
        try {
          const result = await integration.agenticWalletService.createAgentWallet(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Create agent wallet error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'create-agent-session': {
        const agentId = process.argv[3];
        const walletId = process.argv[4];
        const capabilities = process.argv[5] || 'trade,balance,stake';
        const maxTradeAmount = process.argv[6];
        if (!agentId || !walletId) {
          console.error('Usage: node src/cli.js create-agent-session <agentId> <walletId> [capabilities] [maxTradeAmount]');
          process.exit(1);
        }
        const params = { agentId, walletId, capabilities: capabilities.split(','), maxTradeAmount: maxTradeAmount ? parseFloat(maxTradeAmount) : undefined };
        try {
          const result = await integration.agenticWalletService.createAgentSession(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Create agent session error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'predict': {
        const symbol = process.argv[3];
        const direction = process.argv[4];
        const amount = process.argv[5];
        const duration = process.argv[6];
        const entryPrice = process.argv[7];
        if (!symbol || !direction || !amount) {
          console.error('Usage: node src/cli.js predict <symbol> <direction> <amount> [duration] [entryPrice]');
          process.exit(1);
        }
        const params = { symbol, direction, amount, duration, entryPrice: entryPrice ? parseFloat(entryPrice) : undefined };
        try {
          const result = await integration.predictionService.placePrediction(params);
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Prediction error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'resolve-pred': {
        const predId = process.argv[3];
        const resultPrice = process.argv[4];
        if (!predId || !resultPrice) {
          console.error('Usage: node src/cli.js resolve-pred <predId> <resultPrice>');
          process.exit(1);
        }
        try {
          const result = await integration.predictionService.resolvePrediction(predId, parseFloat(resultPrice));
          console.log(JSON.stringify(result, null, 2));
        } catch (err) {
          console.error('Resolve prediction error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'init': {
        console.log(`Integration initialized. Mode: ${integration.mode}`);
        console.log(`Testnet: ${integration.binance.isTestnet()}`);
        console.log(`Base URL: ${integration.binance.baseUrl}`);
        console.log('Withdrawal: DISABLED');
        break;
      }
      case 'audit': {
        const limit = parseInt(process.argv[3]) || 50;
        const entries = integration.getAuditLog(limit);
        console.log(JSON.stringify(entries, null, 2));
        break;
      }
      case 'dashboard': {
        const path = require('path');
        const dashboardPath = path.resolve(__dirname, 'ui', 'dashboard.html');
        console.log(dashboardPath);
        break;
      }
      case 'server': {
        require('./server');
        break;
      }
      case 'all-perms': {
        const checks = await integration._checkAllPermissions();
        console.log(JSON.stringify(checks, null, 2));
        break;
      }
      case 'earn-perms': {
        try {
          const perms = await integration.earnService.checkPermissions();
          console.log(JSON.stringify(perms, null, 2));
        } catch (err) {
          console.error('Earn permissions error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'futures-perms': {
        try {
          const perms = await integration.futuresService.checkPermissions();
          console.log(JSON.stringify(perms, null, 2));
        } catch (err) {
          console.error('Futures permissions error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'margin-perms': {
        try {
          const perms = await integration.marginService.checkPermissions();
          console.log(JSON.stringify(perms, null, 2));
        } catch (err) {
          console.error('Margin permissions error:', err.message);
          process.exit(1);
        }
        break;
      }
      case 'options-perms': {
        try {
          const perms = await integration.optionsService.checkPermissions();
          console.log(JSON.stringify(perms, null, 2));
        } catch (err) {
          console.error('Options permissions error:', err.message);
          process.exit(1);
        }
        break;
      }
      default:
        printHelp();
        process.exit(1);
    }

    integration.stopServices();
  } catch (err) {
    console.error('Error:', err.message);
    integration.stopServices();
    process.exit(1);
  }
}

main();