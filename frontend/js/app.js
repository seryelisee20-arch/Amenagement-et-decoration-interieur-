/**
 * ORCA Déco CI - Contrôleur principal de l'interface
 */

import { store } from './store.js';
import { apiMock, SCENARIOS_SIMULATION } from './api-mock.js';
import { PAYS_MOBILE_MONEY } from './data.js';

export const formatFCFA = (valeur) => {
  return new Intl.NumberFormat('fr-FR').format(valeur) + ' FCFA';
};

class OrcaAppController {
  constructor() {
    this.pageActive = 'overview';
    this.operateurActif = 'wave';
    this.selectionCheckout = {
      'ORC-SAL-01': 1
    };
    this.montantCommande = 485000;
  }

  async init() {
    this.lierElements();
    this.attacherEvenements();

    const connected = await store.synchroniserAvecBackend();
    this.mettreAJourBadgeBackend(connected);

    if (connected) {
      await apiMock.chargerScenarioServeur();
      await apiMock.chargerLogsServeur();
    } else {
      this.initialiserTerminalLogs();
    }

    this.render();
    await this.traiterRetourWave();

    // Abonnement aux changements du Store
    store.abonner((evt, payload) => {
      if (evt === 'api_log') {
        this.renderLogTerminal(payload);
      } else if (evt === 'api_logs_replaced') {
        this.renderAllTerminalLogs(payload);
      } else {
        this.render();
      }
    });
  }

  mettreAJourBadgeBackend(connected) {
    const badge = document.getElementById('backendStatusBadge');
    if (!badge) return;
    if (connected) {
      badge.innerHTML = `<span style="width: 6px; height: 6px; border-radius: 50%; background: #10b981;"></span> API Back-End SQLite connectée`;
      badge.style.color = '#059669';
      badge.style.background = '#ecfdf5';
    } else {
      badge.innerHTML = `<span style="width: 6px; height: 6px; border-radius: 50%; background: #f59e0b;"></span> Mode local hors-ligne`;
      badge.style.color = '#b45309';
      badge.style.background = '#fffbeb';
    }
  }

  lierElements() {
    this.navLinks = document.querySelectorAll('.nav-link');
    this.pageViews = document.querySelectorAll('.page-view');
    this.topBarTitle = document.getElementById('topBarTitle');
    this.topBarSubtitle = document.getElementById('topBarSubtitle');
    this.btnQuickReset = document.getElementById('btnQuickReset');
    this.resultModal = document.getElementById('resultModal');
  }

  attacherEvenements() {
    // Navigation dans la barre latérale
    this.navLinks.forEach(link => {
      link.addEventListener('click', () => {
        const page = link.dataset.page;
        this.navigate(page);
      });
    });

    // Raccourci clavier discret (Alt + R) pour réinitialiser la base de démonstration
    document.addEventListener('keydown', async (e) => {
      if (e.altKey && (e.key === 'r' || e.key === 'R')) {
        e.preventDefault();
        if (!confirm('Réinitialiser les données de démonstration ?')) return;
        await store.reinitialiserDonnees();
        if (store.backendConnecte) {
          await apiMock.chargerScenarioServeur();
          await apiMock.chargerLogsServeur();
        }
        this.render();
      }
    });

    // Sélection des opérateurs dans l'espace client
    const opCards = document.querySelectorAll('.operator-option-card');
    opCards.forEach(card => {
      card.addEventListener('click', () => {
        opCards.forEach(c => c.classList.remove('selected'));
        card.classList.add('selected');
        this.operateurActif = card.dataset.op;
        this.mettreAJourBoutonPaiement();
        this.validerTelephoneEnDirect();
      });
    });

    // Initialisation du sélecteur de pays Mobile Money & restriction stricte chiffres
    this.initialiserChampTelephone();

    // Soumission du paiement
    const btnSubmit = document.getElementById('btnSubmitPayment');
    if (btnSubmit) {
      btnSubmit.addEventListener('click', () => this.lancerPaiement());
    }

    // Filtres transactions
    document.getElementById('transactionsSearchInput')?.addEventListener('input', () => this.renderTransactions());
    document.getElementById('transactionsStatusFilter')?.addEventListener('change', () => this.renderTransactions());
    document.getElementById('transactionsOpFilter')?.addEventListener('change', () => this.renderTransactions());
    document.getElementById('btnExportTransactions')?.addEventListener('click', () => this.exporterTransactionsCsv());

    // Clic pour fermer modale
    this.resultModal?.addEventListener('click', (e) => {
      if (e.target === this.resultModal) {
        this.resultModal.classList.remove('active');
      }
    });
  }

  navigate(pageId) {
    this.pageActive = pageId;

    this.navLinks.forEach(link => {
      link.classList.toggle('active', link.dataset.page === pageId);
    });

    this.pageViews.forEach(view => {
      view.classList.toggle('active', view.id === `page-${pageId}`);
    });

    // Mettre à jour l'en-tête
    const titres = {
      overview: {
        title: "Vue d'ensemble",
        subtitle: "Suivi des encaissements Mobile Money pour ORCA Déco Marcory"
      },
      checkout: {
        title: "Espace client",
        subtitle: "Finalisez votre commande de mobilier en toute sérénité"
      },
      transactions: {
        title: "Transactions",
        subtitle: "Historique exhaustif et audit des règlements Mobile Money"
      },
      reports: {
        title: "Rapports",
        subtitle: "Analyse des performances et ventilation par opérateur"
      },
      simulator: {
        title: "Simulateur passerelle",
        subtitle: "Tests des différents retours opérateur"
      }
    };

    const info = titres[pageId] || titres.overview;
    if (this.topBarTitle) this.topBarTitle.textContent = info.title;
    if (this.topBarSubtitle) this.topBarSubtitle.textContent = info.subtitle;

    this.render();
  }

  render() {
    this.renderKPIs();
    this.renderOverviewTable();
    this.renderCheckoutArticles();
    this.renderTransactions();
    this.renderRapports();
    this.renderSimulateur();
  }

  // --- RENDU DES KPIS (VUE D'ENSEMBLE) ---
  renderKPIs() {
    const kpis = store.getKPIs();

    // Overview KPIs
    const elCount = document.getElementById('kpiTotalCount');
    const elPending = document.getElementById('kpiPendingCount');
    const elFailed = document.getElementById('kpiFailedCount');
    const elAmount = document.getElementById('kpiTotalAmount');

    if (elCount) elCount.textContent = kpis.totalTransactions;
    if (elPending) elPending.textContent = kpis.enAttente;
    if (elFailed) elFailed.textContent = kpis.echouees;
    if (elAmount) elAmount.textContent = formatFCFA(kpis.totalEncaisse || 387000);

    // Reports KPIs
    const repAmount = document.getElementById('repTotalAmount');
    const repSuccess = document.getElementById('repSuccessCount');
    const repPending = document.getElementById('repPendingCount');
    const repFailed = document.getElementById('repFailedCount');

    if (repAmount) repAmount.textContent = formatFCFA(kpis.totalEncaisse || 387000);
    if (repSuccess) repSuccess.textContent = kpis.nbReussies;
    if (repPending) repPending.textContent = kpis.enAttente;
    if (repFailed) repFailed.textContent = kpis.echouees;
  }

  // --- DERNIÈRES TRANSACTIONS (VUE D'ENSEMBLE) ---
  renderOverviewTable() {
    const tbody = document.getElementById('overviewTableBody');
    if (!tbody) return;

    const items = store.transactions.slice(0, 5);

    tbody.innerHTML = items.map(t => {
      const opBadgeClass = `op-icon-${t.operateur}`;
      const opNom = {
        wave: 'Wave',
        orange: 'Orange Money',
        mtn: 'MTN MoMo',
        moov: 'Moov Money'
      }[t.operateur] || t.operateur;

      const statutLibelle = {
        reussi: 'Validé',
        en_attente: 'En attente',
        echoue: 'Échoué',
        annule: 'Annulé'
      }[t.statut] || t.statut;

      return `
        <tr>
          <td><strong>${t.refVente}</strong></td>
          <td>
            <div style="display: flex; align-items: center; gap: 8px;">
              <span class="op-icon-badge ${opBadgeClass}" style="width: 22px; height: 22px; font-size: 0.65rem; border-radius: 4px;">
                ${t.operateur.substring(0, 2).toUpperCase()}
              </span>
              <span>${opNom}</span>
            </div>
          </td>
          <td><strong>${formatFCFA(t.montant)}</strong></td>
          <td>
            <span class="status-pill ${t.statut}">${statutLibelle}</span>
          </td>
        </tr>
      `;
    }).join('');
  }

  // --- ARTICLES DANS L'ESPACE CLIENT ---
  getArticlesCheckoutSelectionnes() {
    const produits = store.produits || [];
    return produits
      .filter(p => (this.selectionCheckout[p.id] || 0) > 0 && p.stock > 0)
      .map(p => ({
        id: p.id,
        nom: p.nom,
        qte: Math.min(this.selectionCheckout[p.id], p.stock),
        prix: p.prix
      }));
  }

  renderCheckoutArticles() {
    const container = document.getElementById('checkoutItemsList');
    if (!container) return;

    const imagesParId = {
      'ORC-SAL-01': 'https://images.unsplash.com/photo-1555041469-a586c61ea9bc?w=200&auto=format&fit=crop&q=80',
      'ORC-TAB-02': 'https://images.unsplash.com/photo-1533090161767-e6ffed986c88?w=200&auto=format&fit=crop&q=80',
      'ORC-LIT-03': 'https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?w=200&auto=format&fit=crop&q=80',
      'ORC-FAU-04': 'https://images.unsplash.com/photo-1586023492125-27b2c045efd7?w=200&auto=format&fit=crop&q=80',
      'ORC-BUF-05': 'https://images.unsplash.com/photo-1538688525198-9b88f6f53126?w=200&auto=format&fit=crop&q=80',
      'ORC-LUM-06': 'https://images.unsplash.com/photo-1507473885765-e6ed057f782c?w=200&auto=format&fit=crop&q=80',
      'ORC-DEC-07': 'https://images.unsplash.com/photo-1600166898405-da9535204843?w=200&auto=format&fit=crop&q=80',
      'ORC-DEC-08': 'https://images.unsplash.com/photo-1618220179428-22790b461013?w=200&auto=format&fit=crop&q=80'
    };
    const fallbackImg = 'https://images.unsplash.com/photo-1586023492125-27b2c045efd7?w=200&auto=format&fit=crop&q=80';

    const produits = store.produits || [];
    container.innerHTML = produits.map(p => {
      const qte = this.selectionCheckout[p.id] || 0;
      const selected = qte > 0 && p.stock > 0;
      const epuise = p.stock <= 0;
      const img = imagesParId[p.id] || fallbackImg;
      const sousTotal = selected ? p.prix * qte : p.prix;

      return `
        <div class="product-item-row selectable ${selected ? 'selected' : ''}" data-product-id="${p.id}" style="${epuise ? 'opacity: 0.5; cursor: not-allowed;' : ''}">
          <input
            type="checkbox"
            class="product-checkbox"
            data-toggle-id="${p.id}"
            ${selected ? 'checked' : ''}
            ${epuise ? 'disabled' : ''}
            aria-label="Sélectionner ${p.nom}"
          />
          <img src="${img}" class="product-thumb" alt="${p.nom}" onerror="this.src='${fallbackImg}'" />
          <div style="flex: 1; min-width: 0;">
            <div class="product-name">${p.nom}</div>
            <div class="product-sub">${p.categorie} • Stock : ${p.stock}</div>
            ${selected ? `
              <div class="product-qty-controls">
                <button type="button" class="qty-btn" data-qty-delta="-1" data-id="${p.id}" aria-label="Diminuer la quantité">−</button>
                <span class="qty-value">${qte}</span>
                <button type="button" class="qty-btn" data-qty-delta="1" data-id="${p.id}" aria-label="Augmenter la quantité">+</button>
              </div>
            ` : ''}
          </div>
          <div style="font-weight: 700; font-size: 0.88rem; white-space: nowrap;">
            ${formatFCFA(sousTotal)}
          </div>
        </div>
      `;
    }).join('');

    container.querySelectorAll('.product-item-row.selectable').forEach(row => {
      row.addEventListener('click', (e) => {
        if (e.target.closest('.qty-btn')) return;
        const pid = row.dataset.productId;
        const prod = produits.find(item => item.id === pid);
        if (!prod || prod.stock <= 0) return;

        if (e.target.matches('.product-checkbox')) {
          this.selectionCheckout[pid] = e.target.checked ? 1 : 0;
        } else {
          this.selectionCheckout[pid] = (this.selectionCheckout[pid] || 0) > 0 ? 0 : 1;
        }
        this.renderCheckoutArticles();
      });
    });

    container.querySelectorAll('.qty-btn').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const pid = btn.dataset.id;
        const delta = Number(btn.dataset.qtyDelta || 0);
        const prod = produits.find(item => item.id === pid);
        if (!prod) return;
        const nextQty = Math.max(0, Math.min(prod.stock, (this.selectionCheckout[pid] || 0) + delta));
        this.selectionCheckout[pid] = nextQty;
        this.renderCheckoutArticles();
      });
    });

    const selectedItems = this.getArticlesCheckoutSelectionnes();
    this.montantCommande = selectedItems.reduce((sum, item) => sum + item.prix * item.qte, 0);

    const elSub = document.getElementById('checkoutOrderSubtotal');
    const elTotal = document.getElementById('checkoutOrderGrandTotal');
    if (elSub) elSub.textContent = formatFCFA(this.montantCommande);
    if (elTotal) elTotal.textContent = formatFCFA(this.montantCommande);

    this.mettreAJourBoutonPaiement();
  }

  initialiserChampTelephone() {
    const select = document.getElementById('checkoutCountrySelect');
    const input = document.getElementById('checkoutPhoneInput');
    if (!select || !input) return;

    select.innerHTML = PAYS_MOBILE_MONEY.map(p =>
      `<option value="${p.dial}">${p.drapeau} ${p.iso} ${p.dial}</option>`
    ).join('');
    select.value = '+225';

    const formaterChiffres = (chiffres, maxLen) => {
      const coupe = chiffres.slice(0, maxLen);
      return coupe.replace(/(\d{2})(?=\d)/g, '$1 ').trim();
    };

    const nettoyerEtFormater = () => {
      const pays = this.getPaysSelectionne();
      const maxDigits = Math.max(...pays.digits);
      const chiffres = input.value.replace(/\D/g, '');
      const formate = formaterChiffres(chiffres, maxDigits);
      if (input.value !== formate) {
        input.value = formate;
      }
      this.validerTelephoneEnDirect();
    };

    // Bloquer strictement toute saisie de lettre ou caractère non numérique au clavier
    input.addEventListener('keydown', (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const touchesAutorisees = [
        'Backspace', 'Delete', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown',
        'Tab', 'Home', 'End', 'Enter'
      ];
      if (touchesAutorisees.includes(e.key)) return;
      if (!/^\d$/.test(e.key)) {
        e.preventDefault();
      }
    });

    input.addEventListener('input', nettoyerEtFormater);
    input.addEventListener('paste', () => setTimeout(nettoyerEtFormater, 0));

    select.addEventListener('change', () => {
      const pays = this.getPaysSelectionne();
      const maxDigits = Math.max(...pays.digits);
      input.placeholder = pays.exemple;
      input.maxLength = maxDigits + Math.floor((maxDigits - 1) / 2);
      this.mettreAJourCompatibiliteOperateurs(pays);
      nettoyerEtFormater();
    });

    const paysInitial = this.getPaysSelectionne();
    this.mettreAJourCompatibiliteOperateurs(paysInitial);
    this.validerTelephoneEnDirect();
  }

  getPaysSelectionne() {
    const dial = document.getElementById('checkoutCountrySelect')?.value || '+225';
    return PAYS_MOBILE_MONEY.find(p => p.dial === dial) || PAYS_MOBILE_MONEY[0];
  }

  mettreAJourCompatibiliteOperateurs(pays) {
    document.querySelectorAll('.operator-option-card').forEach(card => {
      const op = card.dataset.op;
      const disponible = pays.operateurs.includes(op);
      card.classList.toggle('unavailable', !disponible);
      card.title = disponible
        ? `${op.toUpperCase()} disponible en ${pays.nom}`
        : `${op.toUpperCase()} indisponible pour ${pays.nom} (${pays.dial})`;
    });
  }

  validerTelephoneEnDirect() {
    const input = document.getElementById('checkoutPhoneInput');
    const group = document.getElementById('checkoutPhoneGroup');
    const feedback = document.getElementById('checkoutPhoneFeedback');
    if (!input || !group || !feedback) return { valide: true };

    const pays = this.getPaysSelectionne();
    const raw = input.value;

    if (/[a-zA-ZÀ-ÿ]/.test(raw)) {
      const err = 'Les lettres sont interdites dans le numéro de téléphone.';
      this._appliquerEtatTelephone(group, feedback, false, err);
      return { valide: false, erreur: err };
    }

    const chiffres = raw.replace(/\D/g, '');
    const op = this.operateurActif;

    if (!chiffres) {
      const err = `Saisissez un numéro ${pays.nom} (${pays.dial}), ex : ${pays.exemple}.`;
      this._appliquerEtatTelephone(group, feedback, false, err);
      return { valide: false, erreur: err };
    }

    if (!pays.operateurs.includes(op)) {
      const dispo = pays.operateurs.map(o => o.toUpperCase()).join(', ');
      const err = `${op.toUpperCase()} n'est pas disponible pour ${pays.nom} (${pays.dial}). Opérateurs disponibles : ${dispo}.`;
      this._appliquerEtatTelephone(group, feedback, false, err);
      return { valide: false, erreur: err };
    }

    if (!pays.digits.includes(chiffres.length)) {
      const attendu = pays.digits.join('/');
      const err = `Numéro incomplet pour ${pays.nom} (${pays.dial}) : ${attendu} chiffres requis (ex : ${pays.exemple}).`;
      this._appliquerEtatTelephone(group, feedback, false, err);
      return { valide: false, erreur: err };
    }

    const prefixOk = pays.mobilePrefixes.some(pref => chiffres.startsWith(pref));
    if (!prefixOk) {
      const err = `Préfixe mobile invalide pour ${pays.nom} (${pays.dial}). Préfixes valides : ${pays.mobilePrefixes.join(', ')}.`;
      this._appliquerEtatTelephone(group, feedback, false, err);
      return { valide: false, erreur: err };
    }

    const opPrefixes = pays.operatorPrefixes?.[op];
    if (opPrefixes && !opPrefixes.some(pref => chiffres.startsWith(pref))) {
      const err = `En ${pays.nom}, un numéro ${op.toUpperCase()} doit commencer par ${opPrefixes.join(' ou ')}.`;
      this._appliquerEtatTelephone(group, feedback, false, err);
      return { valide: false, erreur: err };
    }

    const okMsg = `Numéro ${pays.nom} (${pays.dial}) valide pour ${op.toUpperCase()}.`;
    this._appliquerEtatTelephone(group, feedback, true, okMsg);
    return { valide: true, numeroComplet: `${pays.dial} ${input.value.trim()}` };
  }

  _appliquerEtatTelephone(group, feedback, valide, message) {
    group.classList.toggle('is-valid', valide);
    group.classList.toggle('is-invalid', !valide);
    feedback.classList.toggle('valid', valide);
    feedback.classList.toggle('error', !valide);
    feedback.textContent = message;
  }

  mettreAJourBoutonPaiement() {
    const btn = document.getElementById('btnSubmitPayment');
    if (!btn) return;

    if (this.montantCommande <= 0) {
      btn.disabled = true;
      btn.textContent = 'Sélectionnez au moins un article';
      return;
    }
    btn.disabled = false;

    const inputTel = document.getElementById('checkoutPhoneInput');
    if (!inputTel) {
      btn.textContent = `Payer ${formatFCFA(this.montantCommande)} via Paystack`;
      return;
    }

    const nomOp = {
      wave: 'Wave',
      orange: 'Orange Money',
      mtn: 'MTN Mobile Money',
      moov: 'Moov Money'
    }[this.operateurActif] || 'Mobile Money';

    btn.textContent = `Payer ${formatFCFA(this.montantCommande)} avec ${nomOp}`;
  }

  // --- TRAITEMENT DU PAIEMENT (BOUTIQUE / ESPACE CLIENT) ---
  async lancerPaiement() {
    const articlesSelectionnes = this.getArticlesCheckoutSelectionnes();
    if (articlesSelectionnes.length === 0 || this.montantCommande <= 0) {
      alert('Veuillez sélectionner au moins un article dans les détails de la réservation.');
      return;
    }

    const hasPhoneInput = Boolean(document.getElementById('checkoutPhoneInput'));
    let telephoneClient = '';
    if (hasPhoneInput) {
      const validation = this.validerTelephoneEnDirect();
      if (!validation.valide) {
        document.getElementById('checkoutPhoneInput')?.focus();
        return;
      }
      telephoneClient = validation.numeroComplet;
    }

    const btn = document.getElementById('btnSubmitPayment');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Préparation du paiement sécurisé...';
    }

    const useHostedCheckout = apiMock.scenarioActif === SCENARIOS_SIMULATION.SUCCES;
    const isWaveDirect = this.operateurActif === 'wave' && useHostedCheckout;

    // Soumission sécurisée via le Back-End API (ou repli local si hors-ligne)
    const res = await apiMock.soumettrePaiement({
      canal: 'en_ligne',
      montant: this.montantCommande,
      client: {
        nom: 'Client ORCA',
        telephone: telephoneClient,
        adresse: 'Marcory Zone 4, Abidjan'
      },
      operateur: this.operateurActif,
      articles: articlesSelectionnes,
      vendeur: 'Espace Client ORCA Déco',
      scenarioOverride: useHostedCheckout ? SCENARIOS_SIMULATION.TIMEOUT_ATTENTE : null,
      useHostedCheckout
    });

    if (btn) {
      btn.disabled = false;
      this.mettreAJourBoutonPaiement();
    }

    this.render();
    const hostedUrl = res.launchUrl || res.waveLaunchUrl;
    if (hostedUrl && res.transaction) {
      if (res.providerGateway === 'fineopay_link') {
        this.afficherRedirectionFineoPay(res.transaction, hostedUrl);
      } else {
        window.location.href = hostedUrl;
      }
      return;
    }
    if (isWaveDirect && res.transaction) {
      this.redirigerVersCheckoutWave(res.transaction);
      return;
    }
    this.afficherResultat(res.transaction, res);
  }

  afficherRedirectionFineoPay(transaction, fineopayUrl) {
    const modal = this.resultModal;
    const body = document.getElementById('resultModalBody');
    if (!modal || !body) {
      window.location.href = fineopayUrl;
      return;
    }

    const opLabels = {
      wave: 'Wave',
      orange: 'Orange Money',
      mtn: 'MTN Mobile Money',
      moov: 'Moov Money'
    };
    const opLabel = opLabels[transaction.operateur] || transaction.operateur.toUpperCase();
    const telComplet = transaction.client?.telephone || '';
    const digitsOnly = telComplet.replace(/^\+\d+\s*/, '').replace(/\s+/g, '');

    body.innerHTML = `
      <div style="text-align: center;">
        <div style="width: 48px; height: 48px; border-radius: 12px; background: #0f172a; color: #ffffff; font-weight: 900; font-size: 1.15rem; display: flex; align-items: center; justify-content: center; margin: 0 auto 12px;">
          FP
        </div>
        <h3 style="font-size: 1.18rem; font-weight: 800; margin-bottom: 6px;">Finaliser sur FineoPay</h3>
        <p style="font-size: 0.83rem; color: #6b7280; margin-bottom: 14px; line-height: 1.45;">
          Votre numéro a bien été validé pour <strong>${opLabel}</strong>. Utilisez exactement ces mêmes informations sur FineoPay :
        </p>

        <div style="background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 10px; padding: 14px; text-align: left; font-size: 0.84rem; margin-bottom: 16px;">
          <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
            <span style="color: #64748b;">Opérateur à choisir :</span>
            <strong>${opLabel}</strong>
          </div>
          <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
            <span style="color: #64748b;">Numéro validé :</span>
            <strong style="color: #0f172a;">${digitsOnly || telComplet}</strong>
          </div>
          <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
            <span style="color: #64748b;">Montant exact :</span>
            <strong style="color: #059669;">${formatFCFA(transaction.montant)}</strong>
          </div>
          <div style="display: flex; justify-content: space-between;">
            <span style="color: #64748b;">Référence ORCA :</span>
            <code>${transaction.refVente}</code>
          </div>
        </div>

        <div id="fineopayCopyHint" style="font-size: 0.76rem; color: #059669; min-height: 18px; margin-bottom: 10px;"></div>

        <div style="display: flex; flex-direction: column; gap: 10px;">
          <button type="button" id="btnGoToFineoPay" class="btn btn-black" style="width: 100%; padding: 13px;">
            Copier le numéro (${digitsOnly}) et ouvrir FineoPay
          </button>
          <button type="button" class="btn btn-white" style="width: 100%;" onclick="document.getElementById('resultModal').classList.remove('active')">
            Fermer (commande conservée en attente)
          </button>
        </div>
      </div>
    `;

    document.getElementById('btnGoToFineoPay')?.addEventListener('click', async () => {
      if (digitsOnly) {
        try {
          await navigator.clipboard.writeText(digitsOnly);
          const hint = document.getElementById('fineopayCopyHint');
          if (hint) hint.textContent = `Numéro ${digitsOnly} copié ! Collez-le sur FineoPay.`;
        } catch (e) {}
      }
      window.location.href = fineopayUrl;
    });

    modal.classList.add('active');
  }

  redirigerVersCheckoutWave(transaction) {
    try {
      sessionStorage.setItem('orca_wave_pending_tx', JSON.stringify(transaction));
    } catch (e) {}

    const params = new URLSearchParams({
      tx: transaction.id || '',
      ref: transaction.refVente || '',
      amount: String(transaction.montant || 0),
      phone: transaction.client?.telephone || ''
    });
    window.location.href = `wave-checkout.html?${params.toString()}`;
  }

  async traiterRetourWave() {
    const params = new URLSearchParams(window.location.search);
    const waveStatus = params.get('wave_status');
    const fineopayReturn = params.get('fineopay_return');
    const cinetpayReturn = params.get('cinetpay_return');
    const paystackReturn = params.get('paystack_return');
    const txId = params.get('tx') || params.get('reference');
    if (!waveStatus && !fineopayReturn && !cinetpayReturn && !paystackReturn) return;

    try {
      window.history.replaceState({}, '', window.location.pathname);
    } catch (e) {}

    let savedResult = null;
    try {
      const raw = sessionStorage.getItem('orca_wave_result');
      if (raw) savedResult = JSON.parse(raw);
      sessionStorage.removeItem('orca_wave_result');
      sessionStorage.removeItem('orca_wave_pending_tx');
    } catch (e) {}

    let tx = store.transactions.find(t => t.id === txId || t.refExterne === txId) || savedResult?.transaction || null;
    if (!tx) return;

    this.navigate('checkout');

    // Si retour depuis Paystack ou CinetPay, interroger le back-end pour vérifier réellement le paiement
    if ((paystackReturn || cinetpayReturn) && tx.statut === 'en_attente' && store.backendConnecte) {
      await apiMock.interrogerStatut(tx.id);
      tx = store.transactions.find(t => t.id === tx.id) || tx;
    }

    // Sécurité : on se fie uniquement au statut réel vérifié côté back-end (jamais à l'URL navigateur)
    if (tx.statut === 'reussi') {
      this.render();
      this.afficherResultat(tx, { succes: true });
      return;
    }

    if (waveStatus === 'cancelled' || tx.statut === 'annule' || tx.statut === 'echoue') {
      this.render();
      this.afficherResultat(tx, {
        succes: false,
        erreur: 'Paiement annulé ou non finalisé. Vous pouvez réessayer ou choisir un autre opérateur.'
      });
      return;
    }

    // Statut conservé EN ATTENTE tant que la passerelle ou le caissier ORCA n'a pas validé
    this.render();
    this.afficherResultat(tx, {
      succes: false,
      attente: true,
      erreur: "Demande enregistrée EN ATTENTE : la vente ne passe à PAYÉE qu'après confirmation serveur de la passerelle ou vérification dans l'onglet Transactions."
    });
  }

  afficherResultat(transaction, res) {
    const modal = this.resultModal;
    const body = document.getElementById('resultModalBody');
    if (!modal || !body) return;

    if (res.succes) {
      body.innerHTML = `
        <div style="text-align: center;">
          <img src="assets/logo_orca_deco.png" alt="ORCA DÉCO" style="height: 46px; margin-bottom: 14px; object-fit: contain;" />
          <div style="width: 44px; height: 44px; background: #ecfdf5; color: #059669; border-radius: 50%; display: flex; align-items: center; justify-content: center; margin: 0 auto 12px; font-size: 1.3rem;">
            &#10003;
          </div>
          <h3 style="font-size: 1.25rem; font-weight: 800; margin-bottom: 6px;">Paiement confirmé !</h3>
          <p style="font-size: 0.85rem; color: #6b7280; margin-bottom: 20px;">
            Votre règlement a été validé par <strong>${transaction.operateur.toUpperCase()}</strong>.<br>
            Référence Vente : <strong>${transaction.refVente}</strong>
          </p>

          <div style="background: #f8fafc; border: 1px solid #e5e7eb; border-radius: 8px; padding: 14px; text-align: left; font-size: 0.82rem; margin-bottom: 20px;">
            <div style="display: flex; justify-content: space-between; margin-bottom: 6px;">
              <span style="color: #6b7280;">Montant débité :</span>
              <strong>${formatFCFA(transaction.montant)}</strong>
            </div>
            <div style="display: flex; justify-content: space-between; margin-bottom: 6px;">
              <span style="color: #6b7280;">Réf. externe opérateur :</span>
              <code>${transaction.refExterne}</code>
            </div>
            <div style="display: flex; justify-content: space-between;">
              <span style="color: #6b7280;">Livraison & montage :</span>
              <span style="color: #059669; font-weight: 600;">Offerts (ORCA Marcory)</span>
            </div>
          </div>

          <div style="display: flex; gap: 10px;">
            <button class="btn btn-black" style="flex: 1;" onclick="window.print()">
              Imprimer le reçu
            </button>
            <button class="btn btn-white" onclick="document.getElementById('resultModal').classList.remove('active')">
              Fermer
            </button>
          </div>
        </div>
      `;
    } else if (res.attente) {
      body.innerHTML = `
        <div style="text-align: center;">
          <div style="width: 52px; height: 52px; background: #fffbeb; color: #d97706; border-radius: 50%; display: flex; align-items: center; justify-content: center; margin: 0 auto 16px; font-size: 1.3rem; font-weight: 700;">
            ...
          </div>
          <h3 style="font-size: 1.25rem; font-weight: 800; margin-bottom: 6px; color: #b45309;">Paiement conservé EN ATTENTE</h3>
          <p style="font-size: 0.85rem; color: #4b5563; margin-bottom: 18px;">
            ${res.erreur || 'La confirmation prestataire n’a pas encore été reçue.'}
          </p>
          <div style="background: #fffbeb; border: 1px solid #fef3c7; border-radius: 8px; padding: 12px; font-size: 0.8rem; color: #92400e; text-align: left; margin-bottom: 20px;">
            Règle RF04 : La vente <strong>${transaction.refVente}</strong> n'est pas supposée réussie. Vérification ultérieure requise.
          </div>
          <div style="display: flex; gap: 10px;">
            <button id="btnModalReconcile" class="btn btn-black" style="flex: 1;">
              Vérifier le statut API
            </button>
            <button class="btn btn-white" onclick="document.getElementById('resultModal').classList.remove('active')">
              Fermer
            </button>
          </div>
        </div>
      `;
      setTimeout(() => {
        document.getElementById('btnModalReconcile')?.addEventListener('click', async () => {
          const btnRec = document.getElementById('btnModalReconcile');
          btnRec.disabled = true;
          btnRec.textContent = 'Interrogation API...';
          const rep = await apiMock.interrogerStatut(transaction.id);
          this.render();
          const refreshed = store.transactions.find(t => t.id === transaction.id) || transaction;
          this.afficherResultat(refreshed, { succes: rep?.verified_status === 'reussi' });
        });
      }, 0);
    } else {
      const refText = transaction?.refVente
        ? `Règle RF04 : La vente <strong>${transaction.refVente}</strong> reste non payée et aucun article n'a été décompté.`
        : `Veuillez corriger les informations saisies avant de relancer le paiement.`;
      body.innerHTML = `
        <div style="text-align: center;">
          <div style="width: 52px; height: 52px; background: #fef2f2; color: #dc2626; border-radius: 50%; display: flex; align-items: center; justify-content: center; margin: 0 auto 16px; font-size: 1.5rem;">
            &times;
          </div>
          <h3 style="font-size: 1.25rem; font-weight: 800; margin-bottom: 6px; color: #b91c1c;">Paiement non finalisé</h3>
          <p style="font-size: 0.85rem; color: #4b5563; margin-bottom: 20px;">
            ${res.erreur || 'L’opération a été refusée ou interrompue.'}
          </p>
          <div style="background: #fef2f2; border: 1px solid #fee2e2; border-radius: 8px; padding: 12px; font-size: 0.8rem; color: #991b1b; text-align: left; margin-bottom: 20px;">
            ${refText}
          </div>
          <button class="btn btn-black" style="width: 100%;" onclick="document.getElementById('resultModal').classList.remove('active')">
            Compris
          </button>
        </div>
      `;
    }

    modal.classList.add('active');
  }

  // Historique des transactions
  renderTransactions() {
    const tbody = document.getElementById('fullTransactionsTableBody');
    if (!tbody) return;

    const filtreTexte = document.getElementById('transactionsSearchInput')?.value.toLowerCase() || '';
    const filtreStatut = document.getElementById('transactionsStatusFilter')?.value || 'tous';
    const filtreOp = document.getElementById('transactionsOpFilter')?.value || 'tous';

    const liste = store.transactions.filter(t => {
      if (filtreStatut !== 'tous' && t.statut !== filtreStatut) return false;
      if (filtreOp !== 'tous' && t.operateur !== filtreOp) return false;
      if (filtreTexte) {
        const full = `${t.id} ${t.refVente} ${t.refExterne} ${t.client.nom} ${t.client.telephone}`.toLowerCase();
        if (!full.includes(filtreTexte)) return false;
      }
      return true;
    });

    if (liste.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="7" style="text-align: center; padding: 30px; color: #9ca3af;">
            Aucune transaction trouvée pour ces critères.
          </td>
        </tr>
      `;
      return;
    }

    tbody.innerHTML = liste.map(t => {
      const opBadgeClass = `op-icon-${t.operateur}`;
      const opNom = {
        wave: 'Wave',
        orange: 'Orange Money',
        mtn: 'MTN MoMo',
        moov: 'Moov Money'
      }[t.operateur] || t.operateur;

      const statutLibelle = {
        reussi: 'Validé',
        en_attente: 'En attente',
        echoue: 'Échoué',
        annule: 'Annulé'
      }[t.statut] || t.statut;

      return `
        <tr>
          <td><strong>${t.refVente}</strong><br><span style="font-size: 0.72rem; color: #9ca3af;">${t.id}</span></td>
          <td>${new Date(t.date).toLocaleDateString('fr-FR')} ${new Date(t.date).toLocaleTimeString('fr-FR', {hour: '2-digit', minute:'2-digit'})}</td>
          <td>${t.client.nom}<br><span style="font-size: 0.72rem; color: #6b7280;">${t.client.telephone}</span></td>
          <td>
            <div style="display: flex; align-items: center; gap: 6px;">
              <span class="op-icon-badge ${opBadgeClass}" style="width: 20px; height: 20px; font-size: 0.6rem; border-radius: 4px;">
                ${t.operateur.substring(0, 2).toUpperCase()}
              </span>
              <span>${opNom}</span>
            </div>
          </td>
          <td><strong>${formatFCFA(t.montant)}</strong></td>
          <td><span class="status-pill ${t.statut}">${statutLibelle}</span></td>
          <td>
            ${t.statut === 'en_attente' ? `
              <button class="btn btn-white btn-reconcile" data-id="${t.id}" style="padding: 4px 8px; font-size: 0.75rem;">
                Vérifier API
              </button>
            ` : `
              <button class="btn btn-white btn-receipt" data-id="${t.id}" style="padding: 4px 8px; font-size: 0.75rem;">
                Reçu
              </button>
            `}
          </td>
        </tr>
      `;
    }).join('');

    tbody.querySelectorAll('.btn-reconcile').forEach(b => {
      b.addEventListener('click', async () => {
        b.disabled = true;
        b.textContent = 'Vérification...';
        await apiMock.interrogerStatut(b.dataset.id);
        this.render();
      });
    });

    tbody.querySelectorAll('.btn-receipt').forEach(b => {
      b.addEventListener('click', () => {
        const t = store.transactions.find(item => item.id === b.dataset.id);
        if (t) this.afficherResultat(t, { succes: t.statut === 'reussi' });
      });
    });
  }

  exporterTransactionsCsv() {
    if (store.backendConnecte) {
      window.location.href = '/api/v1/transactions/export';
      return;
    }

    const entetes = ['Ref_Vente', 'ID_Paiement', 'Date', 'Client', 'Telephone', 'Operateur', 'Montant_FCFA', 'Statut', 'Ref_Externe'];
    const lignes = store.transactions.map(t => [
      t.refVente,
      t.id,
      t.date,
      `"${t.client.nom}"`,
      t.client.telephone,
      t.operateur,
      t.montant,
      t.statut,
      t.refExterne
    ]);

    const csv = 'data:text/csv;charset=utf-8,\uFEFF' + [entetes.join(';'), ...lignes.map(e => e.join(';'))].join('\n');
    const encoded = encodeURI(csv);
    const a = document.createElement('a');
    a.href = encoded;
    a.download = `ORCA_Deco_Transactions_${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  // Rapports par opérateur
  renderRapports() {
    const kpis = store.getKPIs();
    const total = kpis.totalEncaisse || 0;

    const waveTotal = kpis.statsOperateurs.wave?.totalOp || 0;
    const orangeTotal = kpis.statsOperateurs.orange?.totalOp || 0;
    const mtnTotal = kpis.statsOperateurs.mtn?.totalOp || 0;
    const moovTotal = kpis.statsOperateurs.moov?.totalOp || 0;

    const wavePct = total > 0 ? Math.round((waveTotal / total) * 100) : 0;
    const orangePct = total > 0 ? Math.round((orangeTotal / total) * 100) : 0;
    const mtnPct = total > 0 ? Math.round((mtnTotal / total) * 100) : 0;
    const moovPct = total > 0 ? Math.round((moovTotal / total) * 100) : 0;

    const wEl = document.getElementById('repWavePercent');
    const oEl = document.getElementById('repOrangePercent');
    const mEl = document.getElementById('repMtnPercent');
    const movEl = document.getElementById('repMoovPercent');

    if (wEl) wEl.textContent = `${wavePct}% (${formatFCFA(waveTotal)})`;
    if (oEl) oEl.textContent = `${orangePct}% (${formatFCFA(orangeTotal)})`;
    if (mEl) mEl.textContent = `${mtnPct}% (${formatFCFA(mtnTotal)})`;
    if (movEl) movEl.textContent = `${moovPct}% (${formatFCFA(moovTotal)})`;

    const setFill = (cls, pct) => {
      const el = document.querySelector(`.progress-bar-fill.${cls}`);
      if (el) el.style.width = `${pct}%`;
    };
    setFill('fill-wave', wavePct);
    setFill('fill-orange', orangePct);
    setFill('fill-mtn', mtnPct);
    setFill('fill-moov', moovPct);
  }

  // --- SIMULATEUR API & LOGS ---
  renderSimulateur() {
    const container = document.getElementById('simScenarioList');
    if (!container) return;

    const scenarios = [
      {
        id: SCENARIOS_SIMULATION.SUCCES,
        name: 'Scénario 1 : Paiement Réussi (Nominal)',
        desc: 'L’opérateur confirme le débit. La vente passe à PAYÉE immédiatement.'
      },
      {
        id: SCENARIOS_SIMULATION.SOLDE_INSUFFISANT,
        name: 'Scénario 2 : Refus Solde Insuffisant (RF06)',
        desc: 'Rejet 402. La vente reste NON PAYÉE, message d’explication clair.'
      },
      {
        id: SCENARIOS_SIMULATION.TIMEOUT_ATTENTE,
        name: 'Scénario 3 : En Attente de Confirmation (RF03)',
        desc: 'Le client tarde à taper son PIN. Statut conservé EN ATTENTE.'
      },
      {
        id: SCENARIOS_SIMULATION.DOUBLON_IDEMPOTENCE,
        name: 'Scénario 4 : Doublon / Idempotence (RF02)',
        desc: 'Deux requêtes identiques. La transaction n’est pas débitée 2 fois.'
      },
      {
        id: SCENARIOS_SIMULATION.INTERRUPTION_RESEAU,
        name: 'Scénario 5 : Interruption Réseau / Timeout',
        desc: 'Statut incertain : conservé en attente de réconciliation.'
      }
    ];

    container.innerHTML = scenarios.map(sc => `
      <div class="scenario-card-btn ${apiMock.scenarioActif === sc.id ? 'active' : ''}" data-sc="${sc.id}">
        <span class="scenario-name">${sc.name}</span>
        <span class="scenario-desc">${sc.desc}</span>
      </div>
    `).join('');

    container.querySelectorAll('.scenario-card-btn').forEach(btn => {
      btn.addEventListener('click', async () => {
        const sc = btn.dataset.sc;
        container.querySelectorAll('.scenario-card-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        await apiMock.setScenario(sc);
      });
    });
  }

  initialiserTerminalLogs() {
    apiMock.logRequete('INIT', 'https://api.orcadeco.ci/v1/gateway', { boutique: 'ORCA Déco Marcory', actif: true }, { operateurs: ['Wave', 'Orange', 'MTN', 'Moov'] }, 200);
  }

  renderAllTerminalLogs(logs) {
    const list = document.getElementById('terminalLogsList');
    if (!list) return;
    list.innerHTML = '';
    [...logs].reverse().forEach(log => this.renderLogTerminal(log));
  }

  renderLogTerminal(log) {
    const list = document.getElementById('terminalLogsList');
    if (!list) return;

    const div = document.createElement('div');
    div.className = `terminal-log-entry code-${log.codeHttp}`;
    div.innerHTML = `
      <div style="display: flex; justify-content: space-between; margin-bottom: 2px;">
        <span style="color: #38bdf8;"><strong>${log.type}</strong> ${log.url}</span>
        <span style="color: #94a3b8;">${log.timestamp} • HTTP ${log.codeHttp}</span>
      </div>
      <div>
        <pre style="margin: 0; color: #cbd5e1; font-family: inherit;">${JSON.stringify(log.reponse, null, 2)}</pre>
      </div>
    `;

    list.prepend(div);
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const app = new OrcaAppController();
  app.init();
  window.orcaApp = app;
});
