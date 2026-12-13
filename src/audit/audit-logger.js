/**
 * Audit Logger
 * 
 * Records every action, toggle change, trade attempt, and system event.
 * Provides an auditable trail for all operations.
 * Withdrawal events are explicitly excluded — they are never logged because
 * they are never permitted.
 */

const fs = require('fs');
const path = require('path');

class AuditLogger {
  constructor(options = {}) {
    this.enabled = options.enabled !== false;
    this.logFile = options.logFile || './logs/audit.log';
    this.maxFileSizeMb = options.maxFileSizeMb || 10;
    this._ensureLogDir();
  }

  _ensureLogDir() {
    const dir = path.dirname(this.logFile);
    if (!fs.existsSync(dir)) {
      fs.mkdirSync(dir, { recursive: true });
    }
  }

  /**
   * Log an audit event.
   * @param {string} event - event type (e.g. 'order_placed', 'toggle_changed')
   * @param {object} details - event details (no secrets, no private keys)
   */
  async log(event, details = {}) {
    if (!this.enabled) return;

    const entry = {
      timestamp: new Date().toISOString(),
      event,
      details,
      // Withdrawal is never logged because it's never permitted
      withdrawal: 'disabled',
    };

    const line = JSON.stringify(entry) + '\n';

    try {
      this._rotateIfNeeded();
      fs.appendFileSync(this.logFile, line);
    } catch (err) {
      console.error('[AuditLogger] Failed to write audit log:', err.message);
    }

    // Also emit to console for visibility
    console.log(`[AUDIT] ${entry.timestamp} ${event}: ${JSON.stringify(details)}`);
  }

  _rotateIfNeeded() {
    try {
      if (fs.existsSync(this.logFile)) {
        const stats = fs.statSync(this.logFile);
        const sizeMb = stats.size / (1024 * 1024);
        if (sizeMb > this.maxFileSizeMb) {
          const rotated = `${this.logFile}.${Date.now()}`;
          fs.renameSync(this.logFile, rotated);
        }
      }
    } catch (err) {
      console.error('[AuditLogger] Rotation error:', err.message);
    }
  }

  /**
   * Read recent audit entries.
   */
  readRecent(limit = 100) {
    if (!fs.existsSync(this.logFile)) return [];
    const lines = fs.readFileSync(this.logFile, 'utf8').trim().split('\n');
    return lines
      .filter(l => l.length > 0)
      .map(l => { try { return JSON.parse(l); } catch { return null; } })
      .filter(Boolean)
      .slice(-limit);
  }
}

module.exports = AuditLogger;