const BinanceClient = require('./src/api/binance-client');
const c = new BinanceClient({
  apiKey: process.env.BINANCE_API_KEY,
  apiSecret: process.env.BINANCE_API_SECRET,
  baseUrl: 'https://api.binance.com'
});
c.getAccount().then(acc => {
  console.log('SUCCESS: canTrade=' + acc.canTrade + ', permissions=' + JSON.stringify(acc.permissions));
  process.exit(0);
}).catch(e => {
  console.error('Error:', e.message);
  process.exit(1);
});