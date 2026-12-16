/**
 * ORCA Déco CI - Client API Back-End & Repli Simulateur Local
 * Conforme aux exigences RF01 à RF07 du cahier des charges
 */

import { store } from './store.js';

const API_BASE = window.location.protocol.startsWith('http') ? '/api/v1' : '';

export const SCENARIOS_SIMULATION = {
  SUCCES: 'succes',
  SOLDE_INSUFFISANT: 'solde_insuffisant',
  TIMEOUT_ATTENTE: 'timeout_attente',
  ANNULATION_CLIENT: 'annulation_client',
  DOUBLON_IDEMPOTENCE: 'doublon_idempotence',
  INTERRUPTION_RESEAU: 'interruption_reseau'
};

class ApiMobileMoneyClient {
  constructor() {
    this.scenarioActif = SCENARIOS_SIMULATION.SUCCES;
    this.delaiReponseMs = 900;
    this.historiqueRequetes = [];
  }

  async setScenario(scenario) {
    this.scenarioActif = scenario;
    if (store.backendConnecte && API_BASE) {
      try {
        await fetch(`${API_BASE}/simulator/scenario`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ scenario })
        });
        await this.chargerLogsServeur();
        return;
      } catch (e) {
        console.warn('Erreur mise à jour scénario serveur:', e);
      }
    }
    this.logRequete('CONFIG', 'SIMULATEUR', { scenario_choisi: scenario }, { status: 'Actif pour le prochain paiement' }, 200);
  }

  async chargerScenarioServeur() {
    if (!store.backendConnecte || !API_BASE) return;
    try {
      const res = await fetch(`${API_BASE}/simulator/scenario`);
      if (res.ok) {
        const data = await res.json();
        if (data.scenario) this.scenarioActif = data.scenario;
      }
    } catch (e) {
      console.warn(e);
    }
  }

  async chargerLogsServeur() {
    if (!store.backendConnecte || !API_BASE) return [];
    try {
      const res = await fetch(`${API_BASE}/logs?limit=30`);
      if (res.ok) {
        const data = await res.json();
        this.historiqueRequetes = data.logs || [];
        store.notifier('api_logs_replaced', this.historiqueRequetes);
        return this.historiqueRequetes;
      }
    } catch (e) {
      console.warn(e);
    }
    return [];
  }

  logRequete(type, url, payload, reponse, codeHttp) {
    const logEntry = {
      timestamp: new Date().toLocaleTimeString('fr-FR'),
      type,
      url,
      payload,
      reponse,
      codeHttp
    };
    this.historiqueRequetes.unshift(logEntry);
    store.notifier('api_log', logEntry);
    return logEntry;
  }

  /**
   * RF02 & RF04 : Initialisation et exécution via l'API Back-End SQLite
   */
  async soumettrePaiement({ canal, montant, client, operateur, articles, vendeur, scenarioOverride = null, useHostedCheckout = false }) {
    const scenario = scenarioOverride || this.scenarioActif;
    if (store.backendConnecte && API_BASE) {
      const res = await fetch(`${API_BASE}/payments/initiate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          canal,
          montant,
          client,
          operateur,
          articles,
          vendeur,
          scenario,
          useHostedCheckout
        })
      });

      const data = await res.json();
      if (data.transaction) {
        store.upsertTransaction(data.transaction);
      } else {
        await store.synchroniserAvecBackend();
      }
      await this.chargerLogsServeur();
      return {
        succes: Boolean(data.succes),
        attente: Boolean(data.attente),
        erreur: data.erreur || data.message,
        code: data.code || res.status,
        reponse: data.reponse,
        launchUrl: data.launchUrl || data.waveLaunchUrl || null,
        waveLaunchUrl: data.waveLaunchUrl || null,
        providerGateway: data.providerGateway || 'sandbox',
        transaction: data.transaction
      };
    }

    // Repli hors-ligne local si le serveur Python n'est pas lancé
    const transaction = store.creerTransaction({ canal, montant, client, operateur, articles, vendeur });
    const res = await this.initierPaiementLocal(transaction, scenario);
    const offlineLaunchUrl = useHostedCheckout
      ? 'https://app.fineopay.com/studio_christ__HI3/christ_elisee_IIY/checkout'
      : null;
    return {
      ...res,
      launchUrl: offlineLaunchUrl,
      waveLaunchUrl: operateur === 'wave' ? offlineLaunchUrl : null,
      providerGateway: useHostedCheckout ? 'fineopay_link' : 'offline',
      transaction
    };
  }

  async initierPaiementLocal(transaction, scenarioForce = null) {
    const scenario = scenarioForce || this.scenarioActif;
    const url = `https://api.gateway-ci.orca-deco.com/v1/payments/${transaction.operateur}/initiate`;
    const payload = {
      internal_reference: transaction.refVente,
      payment_id: transaction.id,
      amount: transaction.montant,
      currency: 'XOF',
      client_msisdn: transaction.client.telephone,
      idempotency_key: `IDEM-${transaction.refVente}-${transaction.montant}`
    };

    if (scenario === SCENARIOS_SIMULATION.DOUBLON_IDEMPOTENCE) {
      await this.attendre(600);
      const reponse = {
        status: 'REJECTED_DUPLICATE',
        message: 'Cette vente a déjà fait l’objet d’un règlement confirmé. Double débit bloqué.',
        transaction_id: transaction.id
      };
      this.logRequete('POST', url, payload, reponse, 409);
      store.mettreAJourStatutTransaction(transaction.id, 'annule', '409_DUPLICATE_REQUEST', reponse.message);
      return { succes: false, erreur: reponse.message, code: 409 };
    }

    this.logRequete('POST', url, payload, { status: 'PENDING_USER_AUTH' }, 202);
    await this.attendre(this.delaiReponseMs);

    if (scenario === SCENARIOS_SIMULATION.SUCCES) {
      const reponse = { status: 'SUCCESS', operator_transaction_id: transaction.refExterne, amount_settled: transaction.montant, currency: 'XOF' };
      this.logRequete('WEBHOOK', '/api/v1/webhooks/momo', reponse, { acknowledged: true }, 200);
      store.mettreAJourStatutTransaction(transaction.id, 'reussi', '200_SUCCESS', `Paiement validé par ${transaction.operateur.toUpperCase()}.`);
      return { succes: true, reponse };
    }
    if (scenario === SCENARIOS_SIMULATION.SOLDE_INSUFFISANT) {
      const reponse = { status: 'FAILED', error_code: 'ERR_INSUFFICIENT_FUNDS', message: 'Solde du compte Mobile Money insuffisant pour finaliser l’achat.' };
      this.logRequete('WEBHOOK', '/api/v1/webhooks/momo', reponse, { acknowledged: true }, 402);
      store.mettreAJourStatutTransaction(transaction.id, 'echoue', '402_INSUFFICIENT_FUNDS', reponse.message);
      return { succes: false, erreur: reponse.message, code: 402 };
    }
    const reponse = { status: 'PENDING', message: 'Statut conservé EN ATTENTE pour vérification ultérieure.' };
    this.logRequete('GET', `${url}/status`, payload, reponse, 202);
    store.mettreAJourStatutTransaction(transaction.id, 'en_attente', '202_PENDING_CLIENT', reponse.message);
    return { succes: false, attente: true, erreur: reponse.message, reponse };
  }

  /**
   * RF07 & Rapprochement auprès du serveur ou repli local
   */
  async interrogerStatut(transactionId) {
    if (store.backendConnecte && API_BASE) {
      const res = await fetch(`${API_BASE}/payments/${encodeURIComponent(transactionId)}/reconcile`, {
        method: 'POST'
      });
      const data = await res.json();
      if (data.transaction) {
        store.upsertTransaction(data.transaction);
      }
      await this.chargerLogsServeur();
      return data.reponse;
    }

    const t = store.transactions.find(item => item.id === transactionId);
    if (!t) return null;
    await this.attendre(600);
    if (t.statut === 'en_attente') {
      store.mettreAJourStatutTransaction(t.id, 'reussi', '200_RESOLVED_MANUAL', 'Rapprochement local réussi.');
    }
    return { operator_ref: t.refExterne, verified_status: t.statut, matched: true };
  }

  attendre(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
  }
}

export const apiMock = new ApiMobileMoneyClient();
