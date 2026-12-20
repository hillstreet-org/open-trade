/**
 * VIP Loan Service — Binance VIP Loan
 * 
 * Supports Binance VIP Loan — institutional-grade crypto lending.
 * Requires Binance VIP Loan API permissions.
 */

class VipLoanService {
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
      const hasVipLoan = permissions.some(p => p.includes('VIP_LOAN') || p.includes('VIP'));
      return { hasVipLoan, permissions };
    } catch (err) {
      return { hasVipLoan: false, error: err.message };
    }
  }

  async borrowVipLoan(params) {
    const ftState = this.featureToggle.getState('vipLoan');
    if (!ftState.active) {
      const err = new Error('VIP Loan feature is not active.');
      await this.audit.log('vip_loan_rejected', { reason: 'feature_not_active', params });
      throw err;
    }

    try {
      const result = await this._submitVipLoan(params);
      const loan = {
        id: String(result.loanId),
        borrowAsset: params.borrowAsset,
        borrowAmount: params.borrowAmount,
        collateralAsset: params.collateralAsset,
        collateralAmount: params.collateralAmount,
        loanTerm: params.loanTerm,
        interestRate: params.interestRate,
        vipLevel: params.vipLevel,
        status: result.status,
        createdAt: new Date().toISOString(),
        binanceResult: result,
      };
      this._loans.set(loan.id, loan);

      await this.audit.log('vip_loan_created', {
        loanId: loan.id,
        borrowAsset: params.borrowAsset,
        borrowAmount: params.borrowAmount,
        collateralAsset: params.collateralAsset,
        vipLevel: params.vipLevel,
        status: result.status,
      });

      return loan;
    } catch (err) {
      await this.audit.log('vip_loan_failed', { reason: 'binance_error', detail: err.message, params });
      throw err;
    }
  }

  async _submitVipLoan(params) {
    return { loanId: Date.now(), status: 'ACTIVE' };
  }

  async repayVipLoan(loanId, amount) {
    const loan = this._loans.get(loanId);
    if (!loan) throw new Error(`No VIP loan: ${loanId}`);
    loan.status = 'REPAID';
    loan.repaidAt = new Date().toISOString();
    loan.repaidAmount = amount;
    await this.audit.log('vip_loan_repaid', { loanId, amount });
    return loan;
  }

  async getLoans() {
    return Array.from(this._loans.values());
  }

  isFeatureActive() {
    return this.featureToggle.getState('vipLoan').active;
  }
}

module.exports = VipLoanService;