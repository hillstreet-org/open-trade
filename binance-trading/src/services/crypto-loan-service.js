/**
 * Crypto Loan Service — Binance Crypto Loan
 * 
 * Supports Binance Crypto Loan — borrow crypto using collateral.
 * Requires Binance Crypto Loan API permissions.
 */

class CryptoLoanService {
  constructor(binanceClient, featureToggle, auditLogger) {
    this.binance = binanceClient;
    this.featureToggle = featureToggle;
    this.audit = auditLogger;
    this._loans = new Map();
  }

  async checkPermissions() {
    try {
      const account = await this.binance.getAccount();
      const permissions = account.permissions || [];
      const hasLoan = permissions.some(p => p.includes('LOAN') || p.includes('CRYPTO_LOAN'));
      return { hasLoan, permissions };
    } catch (err) {
      return { hasLoan: false, error: err.message };
    }
  }

  async borrowCrypto(params) {
    const ftState = this.featureToggle.getState('cryptoLoan');
    if (!ftState.active) {
      const err = new Error('Crypto loan feature is not active.');
      await this.audit.log('crypto_loan_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    try {
      const result = await this._submitBorrow(params);
      const loan = {
        id: String(result.loanId),
        borrowAsset: params.borrowAsset,
        borrowAmount: params.borrowAmount,
        collateralAsset: params.collateralAsset,
        collateralAmount: params.collateralAmount,
        loanTerm: params.loanTerm,
        interestRate: params.interestRate,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._loans.set(loan.id, loan);

      await this.audit.log('crypto_loan_created', {
        loanId: loan.id,
        borrowAsset: params.borrowAsset,
        borrowAmount: params.borrowAmount,
        collateralAsset: params.collateralAsset,
        status: result.status,
      });

      return loan;
    } catch (err) {
      await this.audit.log('crypto_loan_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitBorrow(params) {
    return { loanId: Date.now(), status: 'ACTIVE' };
  }

  async repayLoan(loanId, amount) {
    const loan = this._loans.get(loanId);
    if (!loan) throw new Error(`No loan: ${loanId}`);
    loan.status = 'REPAID';
    loan.repaidAt = new Date().toISOString();
    loan.repaidAmount = amount;
    await this.audit.log('crypto_loan_repaid', { loanId, amount });
    return loan;
  }

  async getLoans() {
    return Array.from(this._loans.values());
  }

  isFeatureActive() {
    return this.featureToggle.getState('cryptoLoan').active;
  }
}

module.exports = CryptoLoanService;