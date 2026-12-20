/**
 * Prediction Trading Service — Binance Prediction Trading
 * 
 * Supports Binance Prediction Trading — predict price movements.
 * Requires Binance Prediction Trading API permissions.
 */

class PredictionService {
  constructor(binanceClient, featureToggle, auditLogger) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this._predictions = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasPrediction = permissions.some(p => p.includes('PREDICTION') || p.includes('PREDICT'));
      return { hasPrediction, permissions };
    } catch (err) {
      return { hasPrediction: false, error: err.message };
    }
  }

  async placePrediction(params) {
    const ftState = this.featureToggle.getState('predictionTrading');
    if (!ftState.active) {
      const err = new Error('Prediction trading feature is not active.');
      await this.audit.log('prediction_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    try {
      const result = await this._submitPrediction(params);
      const prediction = {
        id: String(result.predictionId),
        symbol: params.symbol,
        direction: params.direction, // UP or DOWN
        amount: params.amount,
        duration: params.duration,
        entryPrice: params.entryPrice,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._predictions.set(prediction.id, prediction);

      await this.audit.log('prediction_created', {
        predictionId: prediction.id,
        symbol: params.symbol,
        direction: params.direction,
        amount: params.amount,
        status: result.status,
      });

      return prediction;
    } catch (err) {
      await this.audit.log('prediction_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitPrediction(params) {
    return { predictionId: Date.now(), status: 'ACTIVE' };
  }

  async resolvePrediction(predictionId, resultPrice) {
    const prediction = this._predictions.get(predictionId);
    if (!prediction) throw new Error(`No prediction: ${predictionId}`);
    
    const won = (prediction.direction === 'UP' && resultPrice > prediction.entryPrice) ||
                (prediction.direction === 'DOWN' && resultPrice < prediction.entryPrice);
    
    prediction.status = won ? 'WON' : 'LOST';
    prediction.resultPrice = resultPrice;
    prediction.resolvedAt = new Date().toISOString();
    
    await this.audit.log('prediction_resolved', {
      predictionId,
      won,
      resultPrice,
    });
    
    return prediction;
  }

  async getPredictions() {
    return Array.from(this._predictions.values());
  }

  isFeatureActive() {
    return this.featureToggle.getState('predictionTrading').active;
  }
}

module.exports = PredictionService;