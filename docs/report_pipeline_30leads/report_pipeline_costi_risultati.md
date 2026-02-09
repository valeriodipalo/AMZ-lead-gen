# Report Pipeline: Costi & Risultati

**Dataset:** `leads_30.csv` — 30 lead Amazon.it, categoria Bellezza
**Data:** Febbraio 2025
**Pipeline:** Enrichment contatti venditori in 4 stage via Apify
**Costo totale effettivo:** ~$1.35

---

## 1. Sommario

Pipeline di 4 stage eseguita su 30 lead Amazon.it nel settore beauty/personal care. Il processo parte dallo scraping dei profili venditore Amazon, cerca le relative pagine aziendali LinkedIn, estrae le liste dipendenti e tenta l'arricchimento email tramite actor Apollo-style.

| Metrica | Risultato |
|---------|-----------|
| Lead in input | 30 |
| Venditori unici processati | 30 |
| Profili Amazon trovati (Stage 1) | 30/30 (100%) |
| Aziende LinkedIn trovate (Stage 2) | 11/30 (37%) |
| Aziende con dipendenti restituiti (Stage 3) | 9/11 (82%) |
| Decision-maker identificati | 17 su 7 aziende |
| Email verificate (Stage 4) | 0 corrispondenze corrette (vedi Sezione 5) |
| **Costo totale pipeline** | **~$1.35** |

La pipeline e' economica e funziona bene fino allo Stage 3. Lo Stage 4 (arricchimento email) necessita di un approccio diverso: l'actor attuale restituisce contatti di aziende sbagliate.

---

## 2. Dati di Input: Export BlackBox (Helium10)

### Parametri di ricerca BlackBox

I dati di partenza sono stati ottenuti tramite **BlackBox Product Database** di Helium10, con i seguenti filtri:

| Parametro | Valore |
|-----------|--------|
| **Marketplace** | Amazon.it |
| **Categoria** | Bellezza (Beauty) |
| **Paese venditore** | Italia |
| **Revenue mensile** | $2.000 - $4.000 |
| **Prezzo** | $10 - $50 |
| **BSR** | 3.000 - 15.000 |
| **Vendite mensili** | 48 - 314 unita' |

### File di export

| File | Contenuto |
|------|-----------|
| `input/IT_AMAZON_blackBoxProducts_1_2026-02-06.xlsx` | Export grezzo BlackBox: 160 prodotti, 105 venditori unici |
| `output/enriched_leads_lqs.csv` | Dopo arricchimento Jungle Scout (LQS, buy box, fees): 160 righe + campi aggiuntivi |
| `output/leads_30.csv` | Selezione top 30 lead per la pipeline di contatto (30 venditori unici, tutti italiani) |

### Criteri di selezione dei 30 lead

Dai 160 prodotti dell'export BlackBox, i 30 lead sono stati selezionati come venditori unici con le migliori combinazioni di:
- Listing Quality Score (Jungle Scout)
- Proprieta' del Buy Box
- Revenue stimato
- Margine netto stimato

Un criterio chiave e' il **Listing Quality Score (LQS)** fornito da Jungle Scout: tutti i prodotti delle aziende considerate hanno un LQS inferiore a 6 (su scala 1-10). Un punteggio basso indica listing con margini di miglioramento significativi (immagini, titoli, bullet point, A+ content), il che rappresenta un'opportunita' concreta per servizi di ottimizzazione listing.

Il dataset finale: 30 prodotti, 30 venditori unici, tutti italiani, categoria Bellezza, fascia di prezzo $9.99 - $45.00, revenue mensile $2.031 - $3.972.

---

## 3. Breakdown Stage per Stage

### Stage 1: Profili Venditore Amazon

| | |
|---|---|
| **Actor** | `junglee/amazon-seller-scraper` |
| **Funzione** | Scraping pagina venditore Amazon.it: ragione sociale, P.IVA, indirizzo, email, feedback |
| **Esecuzioni** | 13 (batch su 30 venditori) |
| **Costo effettivo** | $0.28 totale (~$0.009/venditore) |
| **Tasso di successo** | 30/30 (100%) |

**Output:** `output/seller_profiles.csv` — 30 righe con ragione sociale, partita IVA, indirizzo legale, email e metriche feedback per ogni venditore.

Tutti i 30 venditori sono stati risolti con successo. Questo stage fornisce la ragione sociale usata come chiave di ricerca per lo Stage 2.

**Aziende trovate (selezione):**
Wellvit srl, UNIONDERMA S.R.L., Nature Cosmetics srls, REDCOIL SPA, Esse Emme SAS, COSMA s.r.l., DIVINA BLK s.r.l.s., Pegasus Italia SRL, Lamacoppa Leaf Sciences srl, BIONATIVA S.P.A., EIDON salus SRL, WEB AL CHILO S.R.L., e altre.

---

### Stage 2: Ricerca Aziende LinkedIn

| | |
|---|---|
| **Actor** | `apimaestro/linkedin-companies-search-scraper` |
| **Funzione** | Ricerca pagine aziendali LinkedIn corrispondenti alla ragione sociale dallo Stage 1 |
| **Esecuzioni** | 30 (una per venditore) |
| **Costo effettivo** | ~$0.24 totale (~$0.008/ricerca) |
| **Tasso di successo** | 11/30 (37%) |

**Output:** `output/linkedin_companies.csv` — 11 righe con URL LinkedIn aziendale, nome e settore.

Il tasso di match del 37% e' in linea con le aspettative per PMI italiane: molti piccoli venditori non hanno pagine aziendali LinkedIn. Il matching usa la ragione sociale da Amazon, che a volte differisce dal nome brand (es. "REDCOIL SPA" per "I Love Riccio").

**Aziende trovate:**

| Venditore Amazon | Azienda LinkedIn | Settore |
|---|---|---|
| Wellvit Integratori | WellVit | Health, Wellness & Fitness |
| MOST Skincare | Most - Technical Cosmetics | Cosmetics |
| I Love Riccio | i Love Riccio | Personal Care Product Manufacturing |
| CorpoeCapelli | ESSE EMME SAS DI Iavarone Silvia & C. | Online and Mail Order Retail |
| DIVINA BLK | DIVINA BLK | Cosmetics |
| Apaxil | Apaxil - Pegasus Italia srl | Wellness and Fitness Services |
| Lamacoppa Leaf Sciences | Lamacoppa Leaf Sciences | Wellness and Fitness Services |
| Bionativa Spa | Bionativa Spa | Pharmaceutical Manufacturing |
| Trico Hair Italy | TriCo Beauty | Personal Care Product Manufacturing |
| EIDON salus srl | EIDON salus srl | Retail Health and Personal Care Products |
| WAC.SHOP | Web Al Chilo Srl | International Trade and Development |

**19 venditori senza match:** nessuna pagina aziendale LinkedIn trovata. Per lo piu' ditte individuali o piccole imprese senza presenza LinkedIn.

---

### Stage 3: Dipendenti Aziende LinkedIn

| | |
|---|---|
| **Actor** | `harvestapi/linkedin-company-employees` |
| **Funzione** | Elenco dipendenti per ciascuna pagina aziendale LinkedIn trovata |
| **Esecuzioni** | 1 (batch, 11 URL aziendali) |
| **Costo effettivo** | $0.564 |
| **Risultati** | 86 profili restituiti, 74 associati a 9 aziende |

**Output:** `output/linkedin_people.csv` — 74 righe con nome, titolo, URL LinkedIn e localita'.

Due aziende (MOST Skincare e Trico Hair Italy) non hanno restituito dipendenti nonostante abbiano pagine LinkedIn. Le restanti 9 aziende hanno prodotto tra 1 e 19 dipendenti ciascuna:

| Azienda | Dipendenti Trovati | Ruoli Rilevanti |
|---|---|---|
| Bionativa Spa | 19 | CEO, CFO, CCO, Marketing Manager |
| I Love Riccio | 19 | CEO, CFO, titolari salone, stilisti |
| WAC.SHOP | 19 | CEO & Founder, COO, Marketing, Amazon specialists |
| CorpoeCapelli | 7 | Amministratore delegato, e-commerce, compliance |
| DIVINA BLK | 5 | COO & co-owner, resp. vendite, communication manager |
| Wellvit Integratori | 2 | Partner |
| Apaxil | 1 | CEO & Founder |
| Lamacoppa Leaf Sciences | 1 | Imprenditore |
| EIDON salus srl | 1 | CRM specialist |

---

### Stage 4: Arricchimento Email (Apollo-style)

| | |
|---|---|
| **Actor** | `code_crafter/leads-finder` |
| **Funzione** | Trovare email verificata per i decision-maker identificati nello Stage 3 |
| **Esecuzioni** | 9 |
| **Costo effettivo** | $0.27 (9 esecuzioni x $0.03 ciascuna) |
| **Tasso di successo** | 9/9 con risultati, ma solo 1 match corretto |

**Output:** `output/apollo_contacts.csv` — 9 righe con nome, titolo, email, URL LinkedIn e dominio aziendale.

**Questo stage non ha funzionato come previsto.** Vedere la Sezione 5 per i dettagli.

---

## 4. Contatti Decision-Maker (output operativo)

Dai 74 dipendenti LinkedIn (Stage 3), sono stati identificati 17 decision-maker su 7 aziende. Questi sono i target operativi per l'outreach.

I file CSV con i contatti sono inclusi in questa cartella, divisi per tier:
- [`contatti_tier1_ceo_fondatori.csv`](./contatti_tier1_ceo_fondatori.csv) — 8 contatti T1
- [`contatti_tier2_csuite_manager.csv`](./contatti_tier2_csuite_manager.csv) — 9 contatti T2

### Tier 1 — CEO / Titolare / Fondatore / AD (8 contatti)

| Nome | Titolo | Azienda | LinkedIn |
|---|---|---|---|
| Hilde Berit Christophersen | CEO & Founder | Apaxil | [Profilo](https://www.linkedin.com/in/ACwAAABhSLABBo8VFmhaIbNtNC39TJpW_gs5HPA) |
| Enrico Russo | CEO | Bionativa Spa | [Profilo](https://www.linkedin.com/in/ACwAAA_AdsIBU6KWRcD_kwXCByjC3yYJGNO76n8) |
| Andrea Mesto | Amministratore delegato | CorpoeCapelli | [Profilo](https://www.linkedin.com/in/ACwAACP_XTEB0swQSBvyo8fMnHHEWD_y4eLn8hg) |
| Paolo Cavaliere | Direttore operativo & co-owner | DIVINA BLK | [Profilo](https://www.linkedin.com/in/ACwAAAqbu8EBY-JAYGFDcZCpnuUT-On8ioQsvI0) |
| I Love Riccio catania | Proprietario salone | I Love Riccio | [Profilo](https://www.linkedin.com/in/ACwAADm_WZMBVvPPscCLi8vTQFBD-3QB4bviQDw) |
| Fulvio Tirrico | Amministratore delegato | I Love Riccio | [Profilo](https://www.linkedin.com/in/ACwAAAbqYRsBah8LxRVWmne_BQ5wzrfTVk1xEt4) |
| Francesco Mondadori | Imprenditore | Lamacoppa Leaf Sciences | [Profilo](https://www.linkedin.com/in/ACwAAFiuTRwBKSsgBMYlI-cJAybFQIVyvfyqu5k) |
| Gianluca Gatti | CEO and Founder | WAC.SHOP | [Profilo](https://www.linkedin.com/in/ACwAAA3TKbIBp2NEAPa8PLlqjtF-G1pVYGIhE2g) |

### Tier 2 — C-suite / Direttore / Manager (9 contatti)

| Nome | Titolo | Azienda | LinkedIn |
|---|---|---|---|
| Salvatore Fabio Castelli | Chief Commercial Officer | Bionativa Spa | [Profilo](https://www.linkedin.com/in/ACwAAAb9RO4BvC7AWf-fcOKrUq1eXVzGAClSp_w) |
| Emanuele Angellotto | CFO | Bionativa Spa | [Profilo](https://www.linkedin.com/in/ACwAACu5DxwBSc2KH_vIup7EP0RBCSPFpDJ0yEI) |
| Alvise Zannetti | Direttore operativo BIOFTA | Bionativa Spa | [Profilo](https://www.linkedin.com/in/ACwAAA_ytVkBGuh-hFX_u2k9k66sG0QXk5TeUWI) |
| Filippo Colca | Marketing Manager | Bionativa Spa | [Profilo](https://www.linkedin.com/in/ACwAAAdkDMwBMvJs0U6UBghhMdcngd5A3fdqjHw) |
| Angela Cunegatti | Responsabile vendite | DIVINA BLK | [Profilo](https://www.linkedin.com/in/ACwAAA20RcEBqjrzqrIY2XZ9nKO38Wn2sK7E3nY) |
| Laura Canever | Communication Manager | DIVINA BLK | [Profilo](https://www.linkedin.com/in/ACwAABSOAVUBBjYK6lmuHpFWS1hJKCYItyqZdAs) |
| ANTONIO D'ADDIO | CFO | I Love Riccio | [Profilo](https://www.linkedin.com/in/ACwAABJqJoQBSG2FlPUlJB9n_5StFT22_fcos7g) |
| Michela Manara | Responsabile marketing | WAC.SHOP | [Profilo](https://www.linkedin.com/in/ACwAACW4xgsBXmvwBoaQhV0li4M-EP9PDhfrxg4) |
| Lorenzo Lo | Chief Operating Officer | WAC.SHOP | [Profilo](https://www.linkedin.com/in/ACwAABpyyBsB_Onv_6iJTE_CyrfDUxED1-jT0xI) |

---

## 5. Problemi Stage 4: Cosa Non Ha Funzionato

### Problema 1: `code_crafter/leads-finder` restituisce aziende sbagliate

L'actor prende nome persona + nome azienda e cerca l'email. Tuttavia restituisce sistematicamente contatti di **aziende diverse** con nomi simili o persone omonime, non i target effettivi.

Esempi di mismatch:

| Target | Azienda Attesa | Email Restituita | Dominio Effettivo |
|---|---|---|---|
| Luciano Grottola | Wellvit srl | lgrottola@ecupharma.it | ecupharma.it |
| Elena Nostrato | EIDON salus srl | elena.nostrato@siemens.com | siemens.com |
| Alfredo Monetti | I Love Riccio | amonetti@theboxriccione.com | theboxriccione.com |
| Francesco Collini | WAC.SHOP | collini@flashstart.com | flashstart.com |
| Maurizio Allegrini | Apaxil | maurizio.allegrini@allegrini.com | allegrini.com |
| Eleonora Vanni | Bionativa Spa | e.vanni@kedrion.com | kedrion.com |
| Mariano Diotto | Lamacoppa Leaf Sciences | m.diotto@iusve.it | iusve.it |

Solo **DIVINA BLK** ha restituito un match plausibile (Paolo Cavaliere -> paolo.cavaliere@divina.style).

L'actor sembra fare un fuzzy match nel suo database di contatti, senza verificare che la persona lavori effettivamente nell'azienda specificata.

### Problema 2: URL LinkedIn interni non risolvibili

Gli URL dei profili LinkedIn dallo Stage 3 usano il formato interno di LinkedIn:
```
https://www.linkedin.com/in/ACwAAABhSLABBo8VFmhaIbNtNC39TJpW_gs5HPA
```

Abbiamo testato `dev_fusion/linkedin-profile-scraper` per risolvere questi URL in profili pubblici, ma l'actor non gestisce questo formato interno — richiede URL standard `/in/username`. Questo impedisce di usare gli URL dallo Stage 3 per scraping diretto dei profili o passarli ad altri tool di arricchimento.

### Problema 3: Il gap email

La pipeline attualmente **non ha un percorso affidabile** da "decision-maker LinkedIn" a "email verificata". Gli approcci testati:

| Approccio | Actor | Risultato |
|---|---|---|
| Ricerca Apollo-style | `code_crafter/leads-finder` | Restituisce aziende sbagliate (vedi sopra) |
| Scraping profilo LinkedIn | `dev_fusion/linkedin-profile-scraper` | Non gestisce URL interni |
| LinkedIn email finder | `snipercoder/linkedin-email-finder` | Testato ($0.001), richiede URL pubblici che non abbiamo |

**Prossimi passi consigliati per Stage 4:**
1. Trovare un actor o servizio che risolva gli ID interni LinkedIn in URL pubblici `/in/username`
2. Usare poi un profile scraper o email finder che accetti URL LinkedIn pubblici
3. In alternativa, usare un servizio diretto di email finding (es. Hunter.io, Snov.io) che accetti dominio aziendale + nome persona

---

## 6. Proiezione Costi a Scala

### Tassi di Conversione Osservati

```
30 lead (input)
 +-> 30 profili venditore     (Stage 1: 100%)
      +-> 11 aziende LinkedIn (Stage 2: 37%)
           +-> 9 con dipendenti (Stage 3: 82% dei match)
                +-> 18 decision-maker (output Stage 3, filtrati)
```

### Costi Unitari (da fatturazione Apify effettiva)

| Stage | Actor | Costo per unita' | Unita' |
|---|---|---|---|
| 1 | `junglee/amazon-seller-scraper` | $0.009 | per venditore |
| 2 | `apimaestro/linkedin-companies-search-scraper` | $0.008 | per ricerca |
| 3 | `harvestapi/linkedin-company-employees` | $0.051 | per azienda |
| 4 | `code_crafter/leads-finder` | $0.030 | per persona |

### Proiezione: 1.000 Lead

| Stage | Input | Output (stima) | Costo |
|---|---|---|---|
| Stage 1: Profili Amazon | 1.000 venditori | 1.000 profili | $9.00 |
| Stage 2: Ricerca LinkedIn | 1.000 ricerche | ~370 aziende | $8.00 |
| Stage 3: Liste dipendenti | ~370 aziende | ~300 con dipendenti, ~600 decision-maker | $18.87 |
| Stage 4: Arricchimento email | ~600 persone | Da definire (serve nuovo approccio) | $18.00* |
| **Totale** | | | **~$54** |

*Il costo Stage 4 assume $0.03/persona se si trova un actor funzionante.

### Proiezione: 1.000 Aziende (partendo da Stage 2)

Se si dispone gia' di 1.000 ragioni sociali verificate (saltando Stage 1):

| Stage | Input | Output (stima) | Costo |
|---|---|---|---|
| Stage 2: Ricerca LinkedIn | 1.000 ricerche | ~370 aziende | $8.00 |
| Stage 3: Liste dipendenti | ~370 aziende | ~300 con dipendenti, ~600 decision-maker | $18.87 |
| Stage 4: Arricchimento email | ~600 persone | Da definire | $18.00* |
| **Totale** | | | **~$45** |

### Osservazioni per lo Scaling

1. **Stage 1 e' praticamente gratuito** — $9 per 1.000 venditori con tasso di successo del 100%
2. **Stage 2 e' il collo di bottiglia principale** — solo il 37% dei venditori ha pagine aziendali LinkedIn, limitando il resto della pipeline
3. **Stage 3 ha il miglior ROI** — $0.05 per azienda produce in media 8+ dipendenti e ~2 decision-maker per azienda
4. **Stage 4 va sostituito** — finche' non si trova un actor affidabile per l'arricchimento email, la pipeline produce nomi decision-maker + ID LinkedIn ma non contatti diretti
5. **Costo totale per 1.000 lead attraverso Stage 1-3: ~$36** — estremamente economico per la qualita' dei dati restituiti

---

## File Inclusi in Questa Cartella

| File | Contenuto |
|------|-----------|
| `report_pipeline_costi_risultati.md` | Questo report |
| `contatti_tier1_ceo_fondatori.csv` | 8 decision-maker Tier 1 (CEO, fondatori, titolari, AD) |
| `contatti_tier2_csuite_manager.csv` | 9 decision-maker Tier 2 (C-suite, direttori, manager) |
