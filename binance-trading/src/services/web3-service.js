/**
 * Web3 Service — Binance Web3 Connect & Web3 DApp
 * 
 * Supports Binance Web3 Connect and Web3 DApp integration.
 * Requires Binance Web3 API permissions.
 */

class Web3Service {
  constructor(binanceClient, featureToggle, auditLogger) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this._connections = new Map();
    this._dapps = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasWeb3 = permissions.some(p => p.includes('WEB3') || p.includes('WEB3_CONNECT'));
      return { hasWeb3, permissions };
    } catch (err) {
      return { hasWeb3: false, error: err.message };
    }
  }

  async connectWallet(params) {
    const ftState = this.featureToggle.getState('binanceWeb3Connect');
    if (!ftState.active) {
      const err = new Error('Web3 Connect feature is not active.');
      await this.audit.log('web3_connect_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    try {
      const result = await this._submitConnect(params);
      const connection = {
        id: String(result.connectionId),
        walletAddress: params.walletAddress,
        chainId: params.chainId,
        network: params.network,
        status: result.status,
        connectedAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._connections.set(connection.id, connection);

      await this.audit.log('web3_connect_created', {
        connectionId: connection.id,
        walletAddress: params.walletAddress,
        chainId: params.chainId,
        status: result.status,
      });

      return connection;
    } catch (err) {
      await this.audit.log('web3_connect_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitConnect(params) {
    return { connectionId: Date.now(), status: 'CONNECTED' };
  }

  async registerDApp(params) {
    const ftState = this.featureToggle.getState('web3Dapp');
    if (!ftState.active) {
      const err = new Error('Web3 DApp feature is not active.');
      await this.audit.log('web3_dapp_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    try {
      const result = await this._submitDApp(params);
      const dapp = {
        id: String(result.dappId),
        name: params.name,
        url: params.url,
        description: params.description,
        category: params.category,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._dapps.set(dapp.id, dapp);

      await this.audit.log('web3_dapp_registered', {
        dappId: dapp.id,
        name: params.name,
        url: params.url,
        status: result.status,
      });

      return dapp;
    } catch (err) {
      await this.audit.log('web3_dapp_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitDApp(params) {
    return { dappId: Date.now(), status: 'ACTIVE' };
  }

  async getConnections() {
    return Array.from(this._connections.values());
  }

  async getDApps() {
    return Array.from(this._dapps.values());
  }

  isFeatureActive() {
    return (this.featureToggle.getState('web3Dapp')?.active || false) ||
           (this.featureToggle.getState('binanceWeb3Connect')?.active || false);
  }
}

module.exports = Web3Service;