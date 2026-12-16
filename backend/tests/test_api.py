"""
ORCA Déco CI - Suite de tests d'intégration et de validation fonctionnelle.

Couvre les critères d'acceptation du cahier des charges :
1. Paiement réussi -> Transaction confirmée, vente au statut `payee`, stock décrémenté.
2. Paiement refusé (solde insuffisant) -> La vente reste `non_payee`, message clair, stock intact.
3. Paiement en attente -> Statut conservé `en_attente`, vérification ultérieure via rapprochement (RF07).
4. Réponse reçue deux fois (idempotence / webhook dupliqué) -> Pas de double comptabilisation ni double décrémentation.
5. Connexion interrompue (timeout) -> Statut non supposé réussi (`en_attente`), vérification nécessaire.
6. Référence inconnue -> 404, aucune vente non correspondante modifiée.
7. Sécurité -> Rejet explicite des champs PIN / code_secret et signature HMAC webhook obligatoire.
"""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

os.environ.setdefault("ORCA_TESTING", "1")

from backend.app import create_server
from backend.db import get_transaction, list_products
from backend.gateway import sign_webhook_payload


class OrcaBackendApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_orca.db"
        self.server = create_server("127.0.0.1", 0, db_path=self.db_path)
        self.port = self.server.server_port
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp_dir.cleanup()

    def _request(self, method: str, path: str, body=None, headers=None):
        req_headers = {"Content-Type": "application/json"}
        if headers:
            req_headers.update(headers)
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base_url + path, data=data, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read()
                ct = resp.headers.get("Content-Type", "")
                parsed = json.loads(raw.decode("utf-8")) if "application/json" in ct else raw.decode("utf-8")
                return resp.status, parsed
        except urllib.error.HTTPError as err:
            raw = err.read()
            err.close()
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except Exception:
                parsed = raw.decode("utf-8", errors="replace")
            return err.code, parsed

    def test_01_health_and_no_secret_leak(self):
        status, data = self._request("GET", "/api/v1/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ok")
        self.assertNotIn("server_only", json.dumps(data))

    def test_02_paiement_reussi_decremente_stock(self):
        avant = {p["id"]: p["stock"] for p in list_products(self.db_path)}
        status, data = self._request(
            "POST",
            "/api/v1/payments/initiate",
            {
                "canal": "en_ligne",
                "operateur": "wave",
                "montant": 485000,
                "client": {"nom": "Aya Koné", "telephone": "+225 07 10 20 30 40"},
                "articles": [{"id": "ORC-SAL-01", "nom": "Canapé Assinie", "qte": 1, "prix": 485000}],
                "scenario": "succes",
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["succes"])
        self.assertEqual(data["transaction"]["statut"], "reussi")
        self.assertEqual(data["transaction"]["statutVente"], "payee")
        apres = {p["id"]: p["stock"] for p in list_products(self.db_path)}
        self.assertEqual(apres["ORC-SAL-01"], avant["ORC-SAL-01"] - 1)

    def test_03_paiement_refuse_vente_reste_non_payee(self):
        avant = {p["id"]: p["stock"] for p in list_products(self.db_path)}
        status, data = self._request(
            "POST",
            "/api/v1/payments/initiate",
            {
                "canal": "magasin",
                "operateur": "mtn",
                "montant": 165000,
                "client": {"nom": "Kouadio Marc", "telephone": "+225 05 11 22 33 44"},
                "articles": [{"id": "ORC-FAU-04", "nom": "Fauteuil Cocody", "qte": 1, "prix": 165000}],
                "scenario": "solde_insuffisant",
            },
        )
        self.assertEqual(status, 402)
        self.assertFalse(data["succes"])
        self.assertEqual(data["transaction"]["statut"], "echoue")
        self.assertEqual(data["transaction"]["statutVente"], "non_payee")
        apres = {p["id"]: p["stock"] for p in list_products(self.db_path)}
        self.assertEqual(apres["ORC-FAU-04"], avant["ORC-FAU-04"])

    def test_04_paiement_en_attente_puis_rapprochement(self):
        status, data = self._request(
            "POST",
            "/api/v1/payments/initiate",
            {
                "canal": "en_ligne",
                "operateur": "orange",
                "montant": 280000,
                "client": {"nom": "Traoré Aminata", "telephone": "+225 07 88 99 00 11"},
                "articles": [{"id": "ORC-BUF-05", "nom": "Enfilade Banco", "qte": 1, "prix": 280000}],
                "scenario": "timeout_attente",
            },
        )
        self.assertEqual(status, 202)
        self.assertTrue(data["attente"])
        tx_id = data["transaction"]["id"]
        self.assertEqual(data["transaction"]["statut"], "en_attente")
        self.assertEqual(data["transaction"]["statutVente"], "en_attente")

        # Rapprochement RF07
        rec_status, rec_data = self._request("POST", f"/api/v1/payments/{tx_id}/reconcile")
        self.assertEqual(rec_status, 200)
        self.assertEqual(rec_data["transaction"]["statut"], "reussi")
        self.assertEqual(rec_data["transaction"]["statutVente"], "payee")

    def test_05_idempotence_cle_et_webhook_duplique(self):
        payload = {
            "canal": "en_ligne",
            "operateur": "wave",
            "montant": 78000,
            "idempotencyKey": "IDEM-UNIQUE-TEST-001",
            "client": {"nom": "Yao Serge", "telephone": "+225 07 22 33 44 55"},
            "articles": [{"id": "ORC-LUM-06", "nom": "Lampadaire Lagune", "qte": 1, "prix": 78000}],
            "scenario": "timeout_attente",
        }
        s1, d1 = self._request("POST", "/api/v1/payments/initiate", payload)
        self.assertEqual(s1, 202)
        tx_id = d1["transaction"]["id"]

        # Deuxième soumission avec la même clé d'idempotence -> bloquée 409
        s2, d2 = self._request("POST", "/api/v1/payments/initiate", payload)
        self.assertEqual(s2, 409)
        self.assertTrue(d2["duplicate"])

        # Webhook signé reçu deux fois -> pas de double décrémentation de stock
        stock_before = {p["id"]: p["stock"] for p in list_products(self.db_path)}["ORC-LUM-06"]
        wh_body = json.dumps({"payment_id": tx_id, "status": "SUCCESS"}).encode("utf-8")
        sig = sign_webhook_payload(wh_body)

        ws1, wd1 = self._request("POST", "/api/v1/webhooks/momo", wh_body, headers={"X-Orca-Signature": sig})
        self.assertEqual(ws1, 200)
        self.assertFalse(wd1["already_processed"])

        ws2, wd2 = self._request("POST", "/api/v1/webhooks/momo", wh_body, headers={"X-Orca-Signature": sig})
        self.assertEqual(ws2, 200)
        self.assertTrue(wd2["already_processed"])

        stock_after = {p["id"]: p["stock"] for p in list_products(self.db_path)}["ORC-LUM-06"]
        self.assertEqual(stock_after, stock_before - 1)

    def test_06_interruption_reseau_non_suppose_reussi(self):
        status, data = self._request(
            "POST",
            "/api/v1/payments/initiate",
            {
                "canal": "magasin",
                "operateur": "moov",
                "montant": 115000,
                "client": {"nom": "N'Guessan Paul", "telephone": "+225 01 44 55 66 77"},
                "articles": [{"id": "ORC-DEC-07", "nom": "Tapis Géométrique", "qte": 1, "prix": 115000}],
                "scenario": "interruption_reseau",
            },
        )
        self.assertEqual(status, 504)
        self.assertEqual(data["transaction"]["statut"], "en_attente")
        self.assertEqual(data["transaction"]["statutVente"], "en_attente")

    def test_07_reference_inconnue_ne_modifie_rien(self):
        before_kpis_status, before_kpis = self._request("GET", "/api/v1/kpis")
        self.assertEqual(before_kpis_status, 200)

        rec_status, rec_data = self._request("POST", "/api/v1/payments/PAY-INEXISTANT-9999/reconcile")
        self.assertEqual(rec_status, 404)
        self.assertEqual(rec_data["error"], "UNKNOWN_REFERENCE")

        wh_body = json.dumps({"payment_id": "PAY-INEXISTANT-9999", "status": "SUCCESS"}).encode("utf-8")
        sig = sign_webhook_payload(wh_body)
        wh_status, _ = self._request("POST", "/api/v1/webhooks/momo", wh_body, headers={"X-Orca-Signature": sig})
        self.assertEqual(wh_status, 404)

        _, after_kpis = self._request("GET", "/api/v1/kpis")
        self.assertEqual(before_kpis, after_kpis)

    def test_08_rejet_pin_et_signature_webhook_invalide(self):
        status, data = self._request(
            "POST",
            "/api/v1/payments/initiate",
            {
                "canal": "en_ligne",
                "operateur": "orange",
                "montant": 50000,
                "pin": "1234",
            },
        )
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "FORBIDDEN_PIN_DATA")

        wh_body = json.dumps({"payment_id": "PAY-CI-2026-9039", "status": "SUCCESS"}).encode("utf-8")
        wh_status, wh_data = self._request(
            "POST", "/api/v1/webhooks/momo", wh_body, headers={"X-Orca-Signature": "bad_sig"}
        )
        self.assertEqual(wh_status, 401)
        self.assertEqual(wh_data["error"], "INVALID_WEBHOOK_SIGNATURE")

        # Vérifier que la transaction en attente n'a pas été modifiée
        tx = get_transaction("PAY-CI-2026-9039", db_path=self.db_path)
        self.assertEqual(tx["statut"], "en_attente")

    def test_09_export_csv_et_static_frontend(self):
        status, csv_text = self._request("GET", "/api/v1/transactions/export")
        self.assertEqual(status, 200)
        self.assertIn("Ref_Vente;ID_Paiement", csv_text)
        self.assertIn("VNT-2026-1042", csv_text)

        html_status, html_text = self._request("GET", "/")
        self.assertEqual(html_status, 200)
        self.assertIn("ORCA DÉCO CI", html_text)

    def test_10_validation_telephone_pays_et_lettres(self):
        # 1. Rejet des lettres dans le numéro
        s1, d1 = self._request(
            "POST",
            "/api/v1/payments/initiate",
            {
                "canal": "en_ligne",
                "operateur": "mtn",
                "montant": 50000,
                "client": {"nom": "Test", "telephone": "+225 05 48 92 11 n"},
            },
        )
        self.assertEqual(s1, 400)
        self.assertEqual(d1["error"], "INVALID_PHONE_CHARS")

        # 2. Pays non pris en charge (ex: France +33)
        s2, d2 = self._request(
            "POST",
            "/api/v1/payments/initiate",
            {
                "canal": "en_ligne",
                "operateur": "wave",
                "montant": 50000,
                "client": {"nom": "Test", "telephone": "+33 6 12 34 56 78"},
            },
        )
        self.assertEqual(s2, 400)
        self.assertEqual(d2["error"], "UNSUPPORTED_COUNTRY")

        # 3. Opérateur indisponible dans le pays (ex: MTN au Sénégal +221)
        s3, d3 = self._request(
            "POST",
            "/api/v1/payments/initiate",
            {
                "canal": "en_ligne",
                "operateur": "mtn",
                "montant": 50000,
                "client": {"nom": "Test", "telephone": "+221 77 123 45 67"},
            },
        )
        self.assertEqual(s3, 400)
        self.assertEqual(d3["error"], "UNSUPPORTED_OPERATOR_COUNTRY")

        # 4. Mauvais préfixe opérateur en Côte d'Ivoire (07 utilisé pour MTN)
        s4, d4 = self._request(
            "POST",
            "/api/v1/payments/initiate",
            {
                "canal": "en_ligne",
                "operateur": "mtn",
                "montant": 50000,
                "client": {"nom": "Test", "telephone": "+225 07 48 92 11 22"},
            },
        )
        self.assertEqual(s4, 400)
        self.assertEqual(d4["error"], "OPERATOR_PREFIX_MISMATCH")

        # 5. Numéro valide d'un autre pays Mobile Money compatible (Sénégal +221 avec Wave)
        s5, d5 = self._request(
            "POST",
            "/api/v1/payments/initiate",
            {
                "canal": "en_ligne",
                "operateur": "wave",
                "montant": 50000,
                "client": {"nom": "Diop Moussa", "telephone": "+221 77 123 45 67"},
                "scenario": "succes",
            },
        )
        self.assertEqual(s5, 200)
        self.assertTrue(d5["succes"])

    def test_11_vercel_handler_rewrite(self):
        from http.server import ThreadingHTTPServer
        from api.index import handler as vercel_handler

        v_server = ThreadingHTTPServer(("127.0.0.1", 0), vercel_handler)
        v_server.db_path = self.db_path
        t = threading.Thread(target=v_server.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{v_server.server_port}/api/index?__path=/api/v1/health"
            with urllib.request.urlopen(url, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["status"], "ok")
        finally:
            v_server.shutdown()
            v_server.server_close()

    def test_12_wave_checkout_link_and_no_phone_leak(self):
        op_status, op_data = self._request("GET", "/api/v1/operators")
        self.assertEqual(op_status, 200)
        wave_meta = next(o for o in op_data["operators"] if o["id"] == "wave")
        self.assertNotIn("beneficiaryPhone", wave_meta)

        from backend import gateway
        ancien_url = gateway.WAVE_PAYMENT_URL
        gateway.WAVE_PAYMENT_URL = "https://pay.wave.com/m/orca-deco-test"
        try:
            p_status, p_data = self._request(
                "POST",
                "/api/v1/payments/initiate",
                {
                    "canal": "en_ligne",
                    "operateur": "wave",
                    "montant": 387000,
                    "client": {"nom": "Client ORCA", "telephone": "+225 07 48 92 11 22"},
                    "scenario": "timeout_attente",
                },
            )
            self.assertEqual(p_status, 202)
            launch_url = p_data.get("waveLaunchUrl", "")
            self.assertTrue(launch_url.startswith("https://pay.wave.com/m/orca-deco-test"))
            self.assertIn("amount=387000", launch_url)
            self.assertIn("reference=", launch_url)
            self.assertNotIn("beneficiaire", p_data)
            tx_id = p_data["transaction"]["id"]
        finally:
            gateway.WAVE_PAYMENT_URL = ancien_url

        r_status, r_data = self._request("POST", f"/api/v1/payments/{tx_id}/reconcile")
        self.assertEqual(r_status, 200)
        self.assertEqual(r_data["transaction"]["statut"], "reussi")

        # Vérifier la page Wave Checkout intégrée sans fuite de numéro personnel
        with urllib.request.urlopen(f"{self.base_url}/wave-checkout.html") as resp:
            self.assertEqual(resp.status, 200)
            wave_html = resp.read().decode("utf-8")
            self.assertIn("Wave Checkout", wave_html)
            self.assertNotIn("05 74 13 88 72", wave_html)
            self.assertNotIn("0574138872", wave_html)

    def test_13_fineopay_checkout_and_secure_callback(self):
        h_status, h_data = self._request("GET", "/api/v1/health")
        self.assertEqual(h_status, 200)
        self.assertIn("fineopayConfigured", h_data)
        self.assertFalse(h_data["fineopayConfigured"])

        from backend import gateway
        old_bcode = gateway.FINEOPAY_BUSINESS_CODE
        old_key = gateway.FINEOPAY_API_KEY
        old_urlopen = gateway.urllib.request.urlopen

        class FakeResp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return json.dumps({
                    "success": True,
                    "data": {
                        "checkoutLink": "https://app.fineopay.com/checkout/orca-test-999",
                        "reference": "FNP-REF-999",
                    },
                }).encode("utf-8")

        gateway.FINEOPAY_BUSINESS_CODE = "BIZ-ORCA-TEST"
        gateway.FINEOPAY_API_KEY = "fp_test_key_64chars"

        def mock_urlopen(req, *args, **kwargs):
            target_url = req.full_url if hasattr(req, "full_url") else str(req)
            if "fineopay.com" in target_url:
                return FakeResp()
            return old_urlopen(req, *args, **kwargs)

        gateway.urllib.request.urlopen = mock_urlopen
        try:
            p_status, p_data = self._request(
                "POST",
                "/api/v1/payments/initiate",
                {
                    "canal": "en_ligne",
                    "operateur": "wave",
                    "montant": 387000,
                    "client": {"nom": "Client ORCA", "telephone": "+225 07 48 92 11 22"},
                    "articles": [{"id": "ORC-SAL-01", "nom": "Canapé", "qte": 1, "prix": 387000}],
                    "scenario": "succes",
                },
            )
            self.assertEqual(p_status, 202)
            self.assertEqual(p_data.get("providerGateway"), "fineopay")
            self.assertEqual(p_data.get("launchUrl"), "https://app.fineopay.com/checkout/orca-test-999")
            # Doit rester EN ATTENTE jusqu'au callback serveur FineoPay
            self.assertEqual(p_data["transaction"]["statut"], "en_attente")
            self.assertEqual(p_data["transaction"]["statutVente"], "en_attente")
            tx_id = p_data["transaction"]["id"]

            # Callback sans businessCode valide rejeté (401)
            bad_status, _ = self._request(
                "POST",
                "/api/v1/webhooks/fineopay",
                {"syncRef": tx_id, "status": "PAID"},
                headers={"businessCode": "MAUVAIS-CODE"},
            )
            self.assertEqual(bad_status, 401)

            # Callback authentifié FineoPay valide la transaction
            cb_status, cb_data = self._request(
                "POST",
                "/api/v1/webhooks/fineopay",
                {"syncRef": tx_id, "status": "PAID"},
                headers={"businessCode": "BIZ-ORCA-TEST"},
            )
            self.assertEqual(cb_status, 200)
            self.assertTrue(cb_data["acknowledged"])
            self.assertFalse(cb_data["already_processed"])
            self.assertEqual(cb_data["transaction"]["statut"], "reussi")
            self.assertEqual(cb_data["transaction"]["statutVente"], "payee")

            # Doublon de callback idempotent
            dup_status, dup_data = self._request(
                "POST",
                "/api/v1/webhooks/fineopay",
                {"syncRef": tx_id, "status": "PAID"},
                headers={"businessCode": "BIZ-ORCA-TEST"},
            )
            self.assertEqual(dup_status, 200)
            self.assertTrue(dup_data["already_processed"])
        finally:
            gateway.FINEOPAY_BUSINESS_CODE = old_bcode
            gateway.FINEOPAY_API_KEY = old_key
            gateway.urllib.request.urlopen = old_urlopen

    def test_14_fineopay_public_checkout_link(self):
        from backend import gateway
        old_url = gateway.FINEOPAY_CHECKOUT_URL
        gateway.FINEOPAY_CHECKOUT_URL = "https://app.fineopay.com/studio_christ__HI3/christ_elisee_IIY/checkout"
        try:
            p_status, p_data = self._request(
                "POST",
                "/api/v1/payments/initiate",
                {
                    "canal": "en_ligne",
                    "operateur": "wave",
                    "montant": 387000,
                    "client": {"nom": "Client ORCA", "telephone": ""},
                    "scenario": "timeout_attente",
                    "useHostedCheckout": True,
                },
            )
            self.assertEqual(p_status, 202)
            self.assertEqual(p_data.get("providerGateway"), "fineopay_link")
            self.assertEqual(
                p_data.get("launchUrl"),
                "https://app.fineopay.com/studio_christ__HI3/christ_elisee_IIY/checkout",
            )
            self.assertEqual(p_data["transaction"]["statut"], "en_attente")
            self.assertEqual(p_data["transaction"]["client"]["telephone"], "Saisi sur FineoPay")

            # Vérifier qu'un numéro invalide comme 93777777 pour Moov CI est rejeté (400)
            bad_moov_status, _ = self._request(
                "POST",
                "/api/v1/payments/initiate",
                {
                    "canal": "en_ligne",
                    "operateur": "moov",
                    "montant": 93383,
                    "client": {"nom": "Client ORCA", "telephone": "+225 93 77 77 77"},
                    "scenario": "timeout_attente",
                    "useHostedCheckout": True,
                },
            )
            self.assertEqual(bad_moov_status, 400)

            # Vérifier qu'un numéro Moov CI valide (01...) est accepté avec le lien FineoPay
            ok_moov_status, ok_moov_data = self._request(
                "POST",
                "/api/v1/payments/initiate",
                {
                    "canal": "en_ligne",
                    "operateur": "moov",
                    "montant": 387000,
                    "client": {"nom": "Client ORCA", "telephone": "+225 01 54 85 40 53"},
                    "scenario": "timeout_attente",
                    "useHostedCheckout": True,
                },
            )
            self.assertEqual(ok_moov_status, 202)
            self.assertEqual(ok_moov_data.get("providerGateway"), "fineopay_link")
            self.assertEqual(ok_moov_data["transaction"]["client"]["telephone"], "+225 01 54 85 40 53")
        finally:
            gateway.FINEOPAY_CHECKOUT_URL = old_url

    def test_15_cinetpay_v2_checkout_and_verify(self):
        h_status, h_data = self._request("GET", "/api/v1/health")
        self.assertEqual(h_status, 200)
        self.assertIn("cinetpayConfigured", h_data)
        self.assertFalse(h_data["cinetpayConfigured"])

        from backend import gateway
        old_key = gateway.CINETPAY_API_KEY
        old_site = gateway.CINETPAY_SITE_ID
        old_urlopen = gateway.urllib.request.urlopen

        captured_init_body = {}

        class FakeCinetResp:
            status = 200

            def __init__(self, payload_dict):
                self._payload = json.dumps(payload_dict).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return self._payload

        def mock_urlopen(req, *args, **kwargs):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if "cinetpay.com/v2/payment/check" in url:
                return FakeCinetResp({
                    "code": "00",
                    "message": "SUCCES",
                    "data": {"amount": "387000", "currency": "XOF", "status": "ACCEPTED"},
                })
            if "cinetpay.com/v2/payment" in url:
                nonlocal captured_init_body
                captured_init_body = json.loads(req.data.decode("utf-8"))
                return FakeCinetResp({
                    "code": "201",
                    "message": "CREATED",
                    "data": {
                        "payment_token": "tok_cinet_123",
                        "payment_url": "https://checkout.cinetpay.com/payment/tok_cinet_123",
                    },
                })
            return old_urlopen(req, *args, **kwargs)

        gateway.CINETPAY_API_KEY = "cinet_test_apikey"
        gateway.CINETPAY_SITE_ID = "999888"
        gateway.urllib.request.urlopen = mock_urlopen
        try:
            p_status, p_data = self._request(
                "POST",
                "/api/v1/payments/initiate",
                {
                    "canal": "en_ligne",
                    "operateur": "moov",
                    "montant": 387000,
                    "client": {"nom": "Client ORCA", "telephone": "+225 01 54 85 40 53"},
                    "articles": [{"id": "ORC-SAL-01", "nom": "Canapé", "qte": 1, "prix": 387000}],
                    "scenario": "succes",
                    "useHostedCheckout": True,
                },
            )
            self.assertEqual(p_status, 202)
            self.assertEqual(p_data.get("providerGateway"), "cinetpay")
            self.assertEqual(p_data.get("launchUrl"), "https://checkout.cinetpay.com/payment/tok_cinet_123")
            self.assertEqual(captured_init_body.get("amount"), 387000)
            self.assertEqual(captured_init_body.get("customer_phone_number"), "+2250154854053")
            self.assertEqual(p_data["transaction"]["statut"], "en_attente")
            cinet_tx_id = p_data["transaction"]["refExterne"]

            # Notification IPN form-urlencoded rejetée si mauvais site_id
            bad_cb, _ = self._request(
                "POST",
                "/api/v1/webhooks/cinetpay",
                {"cpm_site_id": "111111", "cpm_trans_id": cinet_tx_id},
            )
            self.assertEqual(bad_cb, 401)

            # Notification IPN valide -> vérifie auprès de /v2/payment/check -> ACCEPTED -> payee
            ok_cb, ok_data = self._request(
                "POST",
                "/api/v1/webhooks/cinetpay",
                {"cpm_site_id": "999888", "cpm_trans_id": cinet_tx_id},
            )
            self.assertEqual(ok_cb, 200)
            self.assertTrue(ok_data["acknowledged"])
            self.assertEqual(ok_data["transaction"]["statut"], "reussi")
            self.assertEqual(ok_data["transaction"]["statutVente"], "payee")
        finally:
            gateway.CINETPAY_API_KEY = old_key
            gateway.CINETPAY_SITE_ID = old_site
            gateway.urllib.request.urlopen = old_urlopen

    def test_16_paystack_ci_checkout_webhook_and_verify(self):
        import hashlib
        import hmac

        h_status, h_data = self._request("GET", "/api/v1/health")
        self.assertEqual(h_status, 200)
        self.assertIn("paystackConfigured", h_data)
        self.assertFalse(h_data["paystackConfigured"])

        from backend import gateway
        old_key = gateway.PAYSTACK_SECRET_KEY
        old_urlopen = gateway.urllib.request.urlopen
        captured_payload = {}

        class FakePaystackResp:
            status = 200

            def __init__(self, d):
                self._b = json.dumps(d).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return self._b

        def mock_urlopen(req, *args, **kwargs):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if "api.paystack.co/transaction/initialize" in url:
                nonlocal captured_payload
                captured_payload = json.loads(req.data.decode("utf-8"))
                return FakePaystackResp({
                    "status": True,
                    "data": {
                        "authorization_url": "https://checkout.paystack.com/orca123test",
                        "reference": captured_payload["reference"],
                    },
                })
            if "api.paystack.co/transaction/verify/" in url:
                return FakePaystackResp({
                    "status": True,
                    "data": {
                        "status": "success",
                        "amount": 38700000,
                        "currency": "XOF",
                    },
                })
            return old_urlopen(req, *args, **kwargs)

        gateway.PAYSTACK_SECRET_KEY = "sk_test_paystack_orca_ci_demo"
        gateway.urllib.request.urlopen = mock_urlopen
        try:
            p_status, p_data = self._request(
                "POST",
                "/api/v1/payments/initiate",
                {
                    "canal": "en_ligne",
                    "operateur": "wave",
                    "montant": 387000,
                    "client": {"nom": "Client ORCA", "telephone": "+225 07 48 92 11 22"},
                    "articles": [{"id": "ORC-SAL-01", "nom": "Canapé", "qte": 1, "prix": 387000}],
                    "scenario": "succes",
                    "useHostedCheckout": True,
                },
            )
            self.assertEqual(p_status, 202)
            self.assertEqual(p_data.get("providerGateway"), "paystack")
            self.assertEqual(p_data.get("launchUrl"), "https://checkout.paystack.com/orca123test")
            # Paystack XOF doit envoyer montant * 100
            self.assertEqual(captured_payload.get("amount"), 38700000)
            self.assertEqual(captured_payload.get("currency"), "XOF")
            self.assertEqual(p_data["transaction"]["statut"], "en_attente")
            tx_id = p_data["transaction"]["id"]

            wh_body = {"event": "charge.success", "data": {"reference": tx_id}}
            raw_wh = json.dumps(wh_body).encode("utf-8")

            # Sans signature HMAC-SHA512 valide -> 401
            bad_wh, _ = self._request("POST", "/api/v1/webhooks/paystack", wh_body, headers={"x-paystack-signature": "bad"})
            self.assertEqual(bad_wh, 401)

            # Avec signature HMAC-SHA512 valide -> vérifie /transaction/verify et passe à payee
            valid_sig = hmac.new(b"sk_test_paystack_orca_ci_demo", raw_wh, hashlib.sha512).hexdigest()
            req = urllib.request.Request(
                f"{self.base_url}/api/v1/webhooks/paystack",
                data=raw_wh,
                headers={"Content-Type": "application/json", "x-paystack-signature": valid_sig},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                cb_data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(cb_data["acknowledged"])
            self.assertEqual(cb_data["transaction"]["statut"], "reussi")
            self.assertEqual(cb_data["transaction"]["statutVente"], "payee")
        finally:
            gateway.PAYSTACK_SECRET_KEY = old_key
            gateway.urllib.request.urlopen = old_urlopen


if __name__ == "__main__":
    unittest.main()
