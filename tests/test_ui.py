"""Test de fumée de l'interface : chaque page s'ouvre et se remplit sans erreur.

Données enregistrées (aucun réseau), application Qt sans fenêtre visible, paramètres isolés.
"""
import re
import sys
import time

import pytest
from PySide6.QtCore import Qt

from footapp.ui.palette import MAX_RESULTS


def wait_idle(app, window, timeout: float = 30.0):
    """Laisse tourner la boucle Qt jusqu'à ce que toutes les tâches de fond soient terminées et appliquées."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if window.runner.is_idle():
            app.processEvents()
            if window.runner.is_idle():
                return
        time.sleep(0.01)
    raise AssertionError("des tâches de fond sont toujours en cours")


@pytest.fixture
def window(qapp, ui_data):
    from footapp.ui.main_window import MainWindow
    from footapp.ui.settings import open_settings

    open_settings().setValue("page", "dashboard")  # la page mémorisée par un test précédent ne compte pas
    crashes = []
    previous_hook = sys.excepthook
    sys.excepthook = lambda *exc: crashes.append(exc)  # exceptions levées dans les slots Qt
    w = MainWindow(data=ui_data, check_updates=False)
    errors = []
    w.runner.error.connect(errors.append)
    w.show()
    wait_idle(qapp, w)
    yield w, errors, crashes
    w.close()
    sys.excepthook = previous_hook


def test_toutes_les_pages_s_ouvrent_sans_erreur(qapp, window):
    w, errors, crashes = window
    assert w.state.ctx is not None
    assert not w.state.players.empty and not w.state.standings.empty
    for key in w.page_keys:
        w.show_page(key)
        wait_idle(qapp, w)
        assert w.stack.currentWidget() is w.page(key)
    assert not crashes, crashes
    assert not errors, errors


def test_pages_construites_a_la_demande(qapp, window):
    w, _, _ = window
    # au lancement, seule la page affichée existe
    assert len(w.pages) == 1


def test_ouverture_d_une_fiche_joueur(qapp, window, meta):
    w, errors, crashes = window
    w.state.open_player.emit(meta["player_id"])
    wait_idle(qapp, w)
    profile = w.page("profile")
    assert w.stack.currentWidget() is profile
    assert profile.player_id == meta["player_id"]
    assert profile.name.text()  # identité affichée
    assert not crashes and not errors, (crashes, errors)


def _open_shots_tab(qapp, w, pid):
    w.state.open_player.emit(pid)
    wait_idle(qapp, w)
    profile = w.page("profile")
    profile.tabs.setCurrentWidget(profile.shots_tab)
    wait_idle(qapp, w)
    return profile


def test_onglet_tirs_et_heatmap(qapp, window, meta, tmp_path):
    w, errors, crashes = window
    profile = _open_shots_tab(qapp, w, meta["shooter_id"])
    assert profile.shot_chart.figure.axes and profile.season_heat_chart.figure.axes
    assert not profile.shots_table.model_.dataframe().empty
    assert profile.shot_kpis["shots"].value.text() not in ("", "-")
    pdf = tmp_path / "f.pdf"
    profile._write_pdf(str(pdf))
    assert pdf.stat().st_size > 10_000
    assert not crashes and not errors, (crashes, errors)


def test_onglet_tirs_gardien(qapp, window):
    w, errors, crashes = window
    players = w.state.players
    gk = int(players[players["pos"] == "G"].iloc[0]["player_id"])
    profile = _open_shots_tab(qapp, w, gk)
    assert profile.shot_chart.figure.texts and not profile.shot_chart.figure.axes  # message, pas de carte
    assert profile.shots_table.model_.dataframe().empty
    assert not crashes and not errors, (crashes, errors)


def test_heatmap_orientation(qapp):
    """Sofascore : y vers la gauche de l'équipe ; sens du jeu vers la droite -> gauche en haut."""
    import numpy as np
    import pandas as pd

    from footapp.ui import charts
    from footapp.ui.widgets import ChartWidget

    chart = ChartWidget()
    charts.heatmap(chart, pd.DataFrame({"x": [50.0] * 30, "y": [90.0] * 30}), "test")
    density = np.asarray(chart.figure.axes[0].collections[0].get_array()).reshape(20, 30)  # (y, x)
    assert density[10:].sum() > 0.9 * density.sum()  # densité dans la moitié haute


def _squad_requests(w):
    return [p for p in w.state.data.client.requested if p.startswith("/team/") and p.endswith("/players")]


def test_valeur_vs_performance(qapp, window):
    w, errors, crashes = window
    assert not _squad_requests(w)  # rien n'est demandé au démarrage
    w.show_page("value")
    wait_idle(qapp, w)
    page = w.page("value")
    n_teams = w.state.players["team_id"].nunique()
    assert len(set(_squad_requests(w))) == n_teams
    under = page.under_table.model_.dataframe()
    over = page.over_table.model_.dataframe()
    assert not under.empty and not over.empty
    assert (under["z"] > 0).all() and (over["z"] < 0).all()
    # onglets sous / surévalués compacts (le détail reste dans « Tous » et l'export)
    def shown(table):
        return list(table.visible_dataframe().columns)
    assert "Nationalité" not in shown(page.under_table) and "z" in shown(page.under_table)
    assert "Nationalité" in shown(page.all_table)
    assert "R²" in page.status.text() and "pas un verdict" in page.status.text()
    assert page.chart.figure.axes and page.chart.figure.axes[0].get_xscale() == "log"
    # cache d'abord puis frais, enchaînés : chaque équipe demandée deux fois au plus, jamais en parallèle
    assert len(_squad_requests(w)) <= 2 * n_teams
    # filtres : valeur maximale
    page.filters.value.setCurrentIndex(page.filters.value.findData(5))
    wait_idle(qapp, w)
    assert (page.all_table.model_.dataframe()["Valeur (M€)"] <= 5).all()
    # autres scores
    for i in range(page.score_box.count()):
        page.score_box.setCurrentIndex(i)
        page._on_score()
        wait_idle(qapp, w)
    # double-clic -> fiche joueur
    opened = []
    w.state.open_player.connect(opened.append)
    page.under_table.row_activated.emit(page.under_table.model_.dataframe().iloc[0])
    assert opened
    assert not crashes and not errors, (crashes, errors)




def test_matchs_vides_au_changement_de_competition(qapp, window):
    """Le match de la compétition précédente ne reste pas affiché pendant le chargement de la suivante."""
    w, errors, crashes = window
    w.show_page("matches")
    wait_idle(qapp, w)
    page = w.page("matches")
    assert page.bundle and page.home_name.text()
    page.set_context(w.state.ctx)
    assert page.bundle is None and not page.home_name.text() and page.score.text() == "-"
    wait_idle(qapp, w)
    assert page.bundle and page.home_name.text()  # puis le dernier match joué est rechargé
    assert not crashes and not errors, (crashes, errors)

def test_indices_sans_joueur_au_dessus_du_minimum(qapp, window):
    w, errors, crashes = window
    w.show_page("indices")
    wait_idle(qapp, w)
    page = w.page("indices")
    page.min_minutes.setValue(page.min_minutes.maximum())  # personne (début de saison, coupe d'Europe)
    wait_idle(qapp, w)
    assert page.table.model_.dataframe().empty
    assert not crashes and not errors, (crashes, errors)


def test_valeur_saison_passee_sans_requete(qapp, window):
    from dataclasses import replace

    w, errors, crashes = window
    w.state.ctx = replace(w.state.ctx, latest=False)
    w.show_page("value")
    wait_idle(qapp, w)
    assert not _squad_requests(w)
    assert w.page("value").under_table.model_.dataframe().empty
    assert w.page("value").chart.figure.texts  # message « saison en cours uniquement »
    assert not crashes and not errors, (crashes, errors)


def test_valeur_5_grands_championnats_sur_demande(qapp, window):
    w, errors, crashes = window
    w.state.big5 = w.state.players.assign(league="Ligue 1")
    page = w.page("value")
    page.scope.setCurrentIndex(page.scope.findData("big5"))
    w.show_page("value")
    wait_idle(qapp, w)
    assert not page.filters.load.isHidden()  # bouton explicite, aucune requête automatique
    assert not _squad_requests(w)
    page.filters.load.click()
    wait_idle(qapp, w)
    assert _squad_requests(w)
    assert not page.all_table.model_.dataframe().empty
    assert not crashes and not errors, (crashes, errors)


def test_recherche_filtre_age_charge_les_valeurs(qapp, window):
    w, errors, crashes = window
    w.show_page("scouting")
    wait_idle(qapp, w)
    page = w.page("scouting")
    assert not _squad_requests(w)  # sans filtre de profil : rien à charger
    page.min_minutes.setValue(0)
    page.filters.age.setValue(23)
    wait_idle(qapp, w)
    assert _squad_requests(w)
    result = page.table.model_.dataframe()
    assert "Âge" in result and (result["Âge"] <= 23).all()
    assert not crashes and not errors, (crashes, errors)


def test_onglet_evolution_et_carriere(qapp, window, meta):
    w, errors, crashes = window
    w.state.open_player.emit(meta["player_id"])
    wait_idle(qapp, w)
    profile = w.page("profile")
    assert not [p for p in w.state.data.client.requested if "/statistics/seasons" in p]  # rien avant l'onglet
    profile.tabs.setCurrentWidget(profile.career_tab)
    wait_idle(qapp, w)
    assert profile.evo_metric.currentData() == "savePct"  # gardien : métrique par défaut du poste
    assert profile.career_chart.figure.axes
    assert not profile.career_table.model_.dataframe().empty
    asked = len(w.state.data.client.requested)
    # changer de métrique, de seuil ou ajouter les coupes d'Europe ne fait que redessiner
    for key in ("keyPasses", "accuratePassesPercentage", "npxg"):
        profile.evo_metric.setCurrentIndex(profile.evo_metric.findData(key))
    profile.evo_europe.setChecked(True)
    profile.evo_reliable.setValue(0)
    wait_idle(qapp, w)
    assert len(w.state.data.client.requested) == asked
    assert "npxG (xG hors penalty) /90" in profile.career_table.model_.dataframe()
    # joueur sans carrière enregistrée (ressources absentes) : message, aucune erreur
    w.state.open_player.emit(meta["shooter_id"])
    wait_idle(qapp, w)
    assert profile.career_chart.figure.texts and profile.career_table.model_.dataframe().empty
    assert not crashes and not errors, (crashes, errors)


def test_onglet_historique_equipe(qapp, window, meta):
    w, errors, crashes = window
    w.show_page("teams")
    wait_idle(qapp, w)
    page = w.page("teams")
    seasons = w.state.data.seasons(meta["ut"])
    past = [f"/unique-tournament/{meta['ut']}/season/{s['id']}/standings/total" for s in seasons[1:6]]
    assert not set(past) & set(w.state.data.client.requested)  # chargé seulement à l'ouverture de l'onglet
    page.history_team.setCurrentIndex(page.history_team.findData(meta["history_team_id"]))
    page.chart_tabs.setCurrentWidget(page.history_tab)
    wait_idle(qapp, w)
    assert set(past) <= set(w.state.data.client.requested)
    assert len(page.history_chart.figure.axes) >= 4
    table = page.history_table.model_.dataframe()
    assert len(table) == 6 and {"Rang", "Pts/match", "xG/match", "PPDA"} <= set(table.columns)
    # autre équipe (données partielles ou absentes : aucune erreur)
    page.history_team.setCurrentIndex((page.history_team.currentIndex() + 1) % page.history_team.count())
    wait_idle(qapp, w)
    assert not crashes and not errors, (crashes, errors)


def _open_prematch(qapp, w, upcoming):
    w.show_page("predictions")
    wait_idle(qapp, w)
    pred = w.page("predictions")
    df = pred.table.model_.dataframe()
    assert "event_id" in df and pred.table.isColumnHidden(list(df.columns).index("event_id"))
    row = df.index[df["event_id"] == upcoming["id"]][0]
    pred.table.row_activated.emit(df.iloc[row])  # double-clic -> state.open_prematch
    wait_idle(qapp, w)
    page = w.page("prematch")
    assert w.stack.currentWidget() is page
    return page


def test_avant_match_depuis_les_pronostics(qapp, window, upcoming, tmp_path):
    w, errors, crashes = window
    page = _open_prematch(qapp, w, upcoming)
    assert page.match_event["id"] == upcoming["id"] and page.bundle
    assert page.k_home.value.text().endswith("%") and page.k_goals.value.text() != "-"
    assert upcoming["home"] in page.match_box.currentText() and page.bundle["info"]["venue"] in page.info.text()
    assert page.pred_chart.figure.axes and page.form_chart.figure.axes
    assert not page.h2h_table.model_.dataframe().empty
    if not page.content["absences"].empty:
        assert "estimations Sofascore" in page.absence_label.text()
    for i in range(page.tabs.count()):
        page.tabs.setCurrentIndex(i)
        wait_idle(qapp, w)
    # PDF construit dans une tâche de fond
    pdf = tmp_path / "avant-match.pdf"
    page.write_pdf(str(pdf))
    wait_idle(qapp, w)
    content = pdf.read_bytes()
    assert content.startswith(b"%PDF")
    assert len(re.findall(rb"/Type\s*/Page[^s]", content)) >= 6
    assert not crashes and not errors, (crashes, errors)


def test_avant_match_compositions_non_enregistrees(qapp, window, upcoming):
    """Autre match (rien d'enregistré : réponses absentes) : messages, aucune erreur."""
    w, errors, crashes = window
    page = _open_prematch(qapp, w, upcoming)
    others = [e for e in page.upcoming if e["id"] != upcoming["id"]]
    if not others:
        pytest.skip("un seul match à venir enregistré")
    page.match_box.setCurrentIndex(page.match_box.findData(others[0]["id"]))
    wait_idle(qapp, w)
    assert page.match_event["id"] == others[0]["id"]
    assert "non communiquées" in page.absence_label.text()
    assert "aucune absence" not in page.absence_label.text().lower()
    assert page.absence_table.model_.dataframe().empty
    assert not crashes and not errors, (crashes, errors)


def test_avant_match_fiabilite_reduite(qapp, window, upcoming):
    """Moins de 5 matchs par équipe : radar et joueurs clés masqués, badge affiché."""
    import pandas as pd

    w, errors, crashes = window
    page = _open_prematch(qapp, w, upcoming)
    tm = w.state.team_matches
    w.state.team_matches = tm[tm["date"] <= tm["date"].sort_values().unique()[2]].reset_index(drop=True)
    page._render()
    assert not page.content["reliable"] and not page.badge.isHidden()
    assert page.content["radar"] is None and page.keys_splitter.isHidden()
    assert all(t.model_.dataframe().empty for t in page.key_tables.values())
    assert isinstance(page.content["standings"], pd.DataFrame)
    assert not crashes and not errors, (crashes, errors)


def test_profil_type_fiche_et_recherche(qapp, window):
    """Pastille et onglet « Profil type » de la fiche joueur, filtre par profil type de la recherche avancée."""
    w, errors, crashes = window
    w.show_page("profile")
    wait_idle(qapp, w)
    page = w.page("profile")
    roles = w.state.roles_for("league")
    assert roles is not None
    assert page.role_badge.text().startswith("Profil type")
    classified = roles.table.iloc[0]
    page.request_player(int(classified["player_id"]))
    wait_idle(qapp, w)
    assert classified["role"] in page.role_badge.text()
    assert "regroupement statistique" in page.role_text.text()
    w.show_page("scouting")
    wait_idle(qapp, w)
    scouting = w.page("scouting")
    i = scouting.role.findData(classified["role"])
    assert i > 0
    scouting.role.setCurrentIndex(i)
    scouting.role.activated.emit(i)
    wait_idle(qapp, w)
    shown = scouting.table.model_.dataframe()
    assert shown.empty or (shown["Profil type"] == classified["role"]).all()
    assert not crashes and not errors, (crashes, errors)


def test_recherche_globale(qapp, window):
    """Ctrl+K : filtre par mots (tous requis, sans casse) puis ouvre la page, l'équipe ou le joueur choisi."""
    w, errors, crashes = window
    wait_idle(qapp, w)
    palette = w.command_palette
    palette.popup()
    kinds = {palette.results.item(i).data(Qt.ItemDataRole.UserRole)[0] for i in range(palette.results.count())}
    assert kinds == {"page", "team", "player"}
    assert palette.results.count() <= MAX_RESULTS

    palette.search.setText("CLASSEMENT")
    assert palette.results.count() == 1
    palette._choose()
    assert w.stack.currentWidget() is w.page("standings") and not palette.isVisible()

    team = w.state.standings["Équipe"].iloc[0]
    palette.popup()
    palette.search.setText(f"{team} équipe")
    assert palette.results.currentItem().data(Qt.ItemDataRole.UserRole) == ("team", team)
    palette._choose()
    wait_idle(qapp, w)
    assert w.stack.currentWidget() is w.page("teams")

    player = w.state.players.sort_values("minutesPlayed").iloc[-1]
    palette.popup()
    palette.search.setText(player["player"])
    kind, value = palette.results.currentItem().data(Qt.ItemDataRole.UserRole)
    assert kind == "player" and value == int(player["player_id"])
    palette._choose()
    wait_idle(qapp, w)
    assert w.stack.currentWidget() is w.page("profile")

    palette.popup()
    palette.search.setText("aucun résultat possible zzz")
    assert palette.results.count() == 0
    palette._choose()  # rien de sélectionné : sans effet
    assert not crashes and not errors, (crashes, errors)


def test_secours_espn(qapp, recorded):
    """Sofascore et Understat indisponibles : classement, résultats et calendrier ESPN, sans plantage."""
    from footapp.data import FootData
    from footapp.ui.main_window import MainWindow
    from footapp.ui.settings import open_settings
    from tests.conftest import FailingClient, ReplayEspn

    open_settings().setValue("page", "standings")
    crashes = []
    previous_hook = sys.excepthook
    sys.excepthook = lambda *exc: crashes.append(exc)
    w = MainWindow(data=FootData(FailingClient(recorded["responses"]), None, ReplayEspn(recorded["espn"])),
                   check_updates=False)
    notices = []
    w.state.notice.connect(notices.append)
    try:
        w.show()
        wait_idle(qapp, w)
        assert w.state.standings.attrs.get("source") == "ESPN"
        for key in ("standings", "teams", "predictions", "prematch"):
            w.show_page(key)
            wait_idle(qapp, w)
        assert w.state.team_matches.attrs.get("source") == "ESPN"
        assert any("ESPN" in n for n in notices)
        assert not crashes, crashes
    finally:
        w.close()
        sys.excepthook = previous_hook


def test_secours_understat_tableau_de_bord(qapp, recorded, meta):
    """Sofascore indisponible : joueurs et classement Understat n'ont pas de team_id, les tops 5 s'affichent quand
    même."""
    from footapp.data import FootData
    from footapp.ui.main_window import MainWindow
    from footapp.ui.settings import open_settings
    from tests.conftest import FailingClient, ReplayUnderstat

    for key, value in (("page", "dashboard"), ("competition", meta["ut"]), ("season_id", meta["sid"])):
        open_settings().setValue(key, value)
    crashes = []
    previous_hook = sys.excepthook
    sys.excepthook = lambda *exc: crashes.append(exc)
    w = MainWindow(data=FootData(FailingClient(recorded["responses"]), ReplayUnderstat(recorded["understat"])),
                   check_updates=False)
    try:
        w.show()
        wait_idle(qapp, w)
        assert w.state.players.attrs.get("source") == "Understat"
        assert not crashes, crashes
        cards = {card.metric_key: card for card in w.page("dashboard").leaders}
        assert all(name.text() and value.text() for _, _, name, value in cards["goals"].rows)
        # Understat ne fournit rien sur la défense : carte vide plutôt que cinq joueurs à 0
        assert not any(name.text() or value.text() for _, _, name, value in cards["defensiveActions"].rows)
    finally:
        w.close()
        sys.excepthook = previous_hook


def test_classement_d_ensemble_et_par_conference_sans_doublon(qapp, window):
    """MLS : classement d'ensemble + conférences ; chaque équipe ne compte qu'une fois."""
    import pandas as pd

    w, errors, crashes = window
    standings = pd.DataFrame({
        "Groupe": ["Est", "Est", "Ensemble", "Ensemble", "Ensemble", "Ensemble", "Ouest", "Ouest"],
        "Pos": [1, 2, 1, 2, 3, 4, 1, 2], "Équipe": ["A", "B", "C", "A", "D", "B", "C", "D"],
        "J": [10] * 8, "G": [5] * 8, "N": [2] * 8, "P": [3] * 8,
        "BP": [20, 10, 30, 20, 15, 10, 30, 15], "BC": [10] * 8, "Diff": [10, 0, 20, 10, 5, 0, 20, 5],
        "Pts": [17, 11, 25, 17, 14, 11, 25, 14], "Pts/match": [1.7, 1.1, 2.5, 1.7, 1.4, 1.1, 2.5, 1.4],
        "team_id": [1, 2, 3, 1, 4, 2, 3, 4]})
    w.state._on_standings(standings)
    dashboard = w.page("dashboard")
    assert dashboard.k_matches.value.text() == "20"  # 4 équipes x 10 matchs / 2
    assert dashboard.k_goals.value.text() == "75"
    xg = w.state.players["expectedGoals"].sum()
    assert dashboard.k_xg.sub.text() == f"buts - xG : {75 - xg:+.1f}"
    assert dashboard.k_leader.value.text() == "C"
    assert list(dashboard.table.model_.dataframe()["Équipe"]) == ["C", "A", "D", "B"]
    teams = [label for kind, label, *_ in w._palette_entries() if kind == "team"]
    assert sorted(teams) == ["A", "B", "C", "D"]
    w.show_page("standings")
    wait_idle(qapp, w)
    page = w.page("standings")
    assert len(page.table.model_.dataframe()) == 8  # le tableau garde les trois classements
    assert len(page.points.figure.axes[0].patches) == 4  # les graphiques, une barre par équipe
    assert not crashes and not errors, (crashes, errors)


def test_classement_avant_le_premier_match(qapp, window):
    """MLS 2027 : classement publié sans aucun match joué. Les graphiques l'annoncent au lieu de planter, puis ne
    comparent que les équipes qui ont joué."""
    import pandas as pd

    def standings(j: list[int]) -> pd.DataFrame:
        return pd.DataFrame({
            "Pos": [1, 2, 3, 4], "Équipe": ["A", "B", "C", "D"], "J": j, "G": j, "N": [0] * 4, "P": [0] * 4,
            "BP": j, "BC": [0] * 4, "Diff": j, "Pts": [3 * n for n in j],
            "Pts/match": [3.0 if n else None for n in j], "team_id": [1, 2, 3, 4]})

    w, errors, crashes = window
    w.show_page("standings")
    wait_idle(qapp, w)
    page = w.page("standings")

    w.state._on_standings(standings([0] * 4))
    wait_idle(qapp, w)
    assert len(page.table.model_.dataframe()) == 4  # le tableau reste affiché
    for chart in (page.scatter, page.points):
        assert [t.get_text() for t in chart.figure.texts] == ["Aucun match joué pour le moment"]
    page._on_team_matches(pd.DataFrame())  # onglet xG : aucun match à compter
    assert [t.get_text() for t in page.luck_chart.figure.texts] == ["Aucun match joué"]

    w.state._on_standings(standings([1, 1, 0, 0]))
    wait_idle(qapp, w)
    assert len(page.points.figure.axes[0].patches) == 2
    assert len(page.scatter.figure.axes[0].collections[0].get_offsets()) == 2
    assert not crashes and not errors, (crashes, errors)


def test_journee_dont_le_seul_match_commence_est_en_direct(qapp, window):
    """Aucun match terminé mais un en direct : la page reste sur la journée et l'affiche."""
    from datetime import datetime

    w, _, crashes = window
    w.show_page("matches")
    wait_idle(qapp, w)
    page = w.page("matches")
    index = page.round_box.currentIndex()
    assert index > 0  # il existe une journée précédente vers laquelle reculer
    live = {"id": -1, "status": "inprogress", "status_label": "2nd half", "date": datetime(2026, 10, 24, 19),
            "home": "A", "away": "B", "home_id": 1, "away_id": 2, "home_score": 1, "away_score": 0}
    upcoming = {**live, "id": -2, "status": "notstarted", "home_score": None, "away_score": None}
    page._auto_round = True
    page._on_events([live, upcoming])
    wait_idle(qapp, w)
    assert page.round_box.currentIndex() == index
    assert page.events_list.currentItem().data(Qt.ItemDataRole.UserRole)["id"] == live["id"]
    assert not crashes, crashes
    page.live_timer.stop()


def test_tailles_de_police_adaptees_a_macos():
    from footapp.ui import theme
    qss = "QLabel { font-size: 9pt; } #A { font-size: 10.5pt; padding: 4px; }"
    assert theme._scale_points(qss, 1) == qss
    assert theme._scale_points(qss, 4 / 3) == "QLabel { font-size: 12pt; } #A { font-size: 14pt; padding: 4px; }"
    assert theme.UI_FONT in theme.stylesheet()


def test_avant_match_classement_par_conference_une_ligne_par_equipe():
    """MLS : classements de conférence puis d'ensemble ; l'avant-match garde la conférence, une ligne par équipe."""
    from datetime import datetime

    import pandas as pd

    from footapp.ui.pages.prematch import compose

    standings = pd.DataFrame({
        "Groupe": ["Est", "Est", "Ensemble", "Ensemble"], "Pos": [1, 15, 1, 29], "Équipe": ["A", "B", "A", "B"],
        "J": [30] * 4, "Pts": [67, 25, 67, 25], "Diff": [23, -24, 23, -24], "BP": [64, 36] * 2, "BC": [41, 60] * 2,
        "team_id": [1, 2, 1, 2]})
    event = {"id": 9, "home": "A", "away": "B", "home_id": 1, "away_id": 2, "date": datetime(2026, 10, 24, 19)}
    c = compose(event, None, None, {}, standings, pd.DataFrame(), None, None)
    table = c["standings"]
    assert list(table["Équipe"]) == ["A", "B"] and list(table["Groupe"]) == ["Est", "Est"]


def test_avant_match_mls_conference_et_rang_xpts_pour_les_deux_equipes(qapp, window, upcoming):
    """MLS 2026 : classements dans l'ordre Est, ensemble, Ouest. Les deux équipes doivent être situées dans leur
    conférence (et pas l'une au classement d'ensemble), position comme rang xPts."""
    import pandas as pd

    from footapp.analysis import xg_table

    w, errors, crashes = window
    page = _open_prematch(qapp, w, upcoming)
    hid, aid = upcoming["home_id"], upcoming["away_id"]
    overall = w.state.standings.drop(columns="Groupe", errors="ignore").sort_values("Pos")
    others = overall.loc[~overall["team_id"].isin([hid, aid]), "team_id"].tolist()
    east, west = [*others[::2], hid], [*others[1::2], aid]  # chaque équipe du match dernière de sa conférence

    def conference(name, ids):
        rows = overall[overall["team_id"].isin(ids)]
        return rows.assign(Groupe=name, Pos=range(1, len(rows) + 1))

    w.state.standings = pd.concat([conference("Est", east), overall.assign(Groupe="Ensemble"),
                                   conference("Ouest", west)], ignore_index=True)
    page._render()
    table = page.content["standings"].set_index("team_id")
    assert sorted(table.index) == sorted([hid, aid])
    assert table.loc[hid, "Groupe"] == "Est" and table.loc[aid, "Groupe"] == "Ouest"

    _, by_id = w.state.model_team_names()
    xpts = xg_table(w.state.team_matches).set_index("Équipe")["xPts"]
    for tid, ids in ((hid, east), (aid, west)):
        ranks = xpts.reindex([by_id[i] for i in ids]).rank(ascending=False, method="min")
        assert table.loc[tid, "Rang xPts"] == ranks[by_id[tid]]
    assert not crashes and not errors, (crashes, errors)


def _conference_standings(played: int):
    """Classement MLS tel qu'il est publié sans classement d'ensemble : deux conférences."""
    import pandas as pd

    return pd.DataFrame({
        "Groupe": ["Est", "Est", "Ouest", "Ouest"], "Pos": [1, 2, 1, 2], "Équipe": ["A", "B", "C", "D"],
        "J": [played] * 4, "G": [5, 3, 9, 6], "N": [2] * 4, "P": [3, 5, 0, 2], "BP": [20, 10, 30, 22],
        "BC": [10] * 4, "Diff": [10, 0, 20, 12], "Pts": [17, 11, 29, 20] if played else [0] * 4,
        "team_id": [1, 2, 3, 4]})


def test_tableau_de_bord_mls_par_conference_classement_calcule(qapp, window):
    w, errors, crashes = window
    dashboard = w.page("dashboard")
    w.state._on_standings(_conference_standings(10))
    assert dashboard.k_leader.value.text() == "C"
    table = dashboard.table.model_.dataframe()
    assert list(table["Équipe"]) == ["C", "D", "A", "B"] and list(table["Pos"]) == [1, 2, 3, 4]
    assert "calculé" in dashboard.table_hint.text()
    assert not crashes and not errors, (crashes, errors)


def test_tableau_de_bord_sans_match_joue_pas_de_leader(qapp, window):
    w, _, crashes = window
    dashboard = w.page("dashboard")
    w.state._on_standings(_conference_standings(0))
    assert dashboard.k_leader.value.text() == "—"
    assert dashboard.k_leader.sub.text() == "aucun match joué"
    assert dashboard.k_matches.value.text() == "0"
    # tout le monde à égalité : pas de classement calculé à montrer
    assert dashboard.table.model_.dataframe().empty and dashboard.table_hint.text() == "aucun match joué"
    assert not crashes, crashes


def test_tableau_de_bord_sans_statistiques_joueurs_rien_de_l_ancienne_competition(qapp, window):
    """Saison pas encore commencée (MLS 2027) : les tops joueurs de la compétition précédente disparaissent."""
    from footapp.ui.state import Context

    w, errors, crashes = window
    dashboard = w.page("dashboard")
    assert any(name.text() for card in dashboard.leaders for _, _, name, _ in card.rows)
    ctx = w.state.ctx
    w.state.set_context(Context(ctx.ut, 1, ctx.competition, "saison sans données"))
    wait_idle(qapp, w)
    assert w.state.players.empty
    for card in dashboard.leaders:
        assert not any(name.text() or name.toolTip() or value.text() for _, _, name, value in card.rows)
    assert dashboard.k_players.value.text() == "—" and dashboard.k_xg.value.text() == "—"
    assert dashboard.table.model_.dataframe().empty
    assert not crashes and not errors, (crashes, errors)


def test_avant_match_secours_sans_identifiants_seules_les_deux_equipes():
    """Secours ESPN : ni le match ni le classement n'ont d'identifiants. On retrouve les équipes par leur nom, sans
    afficher tout le classement ; la conférence est donnée sans le nom de la compétition."""
    from datetime import datetime

    import pandas as pd

    from footapp.ui.pages.prematch import compose

    standings = pd.DataFrame({
        "Groupe": ["MLS 2027, Eastern Conference"] * 2 + ["MLS 2027, Western Conference"] * 2,
        "Pos": [1, 2, 1, 2], "Équipe": ["A", "B", "C", "D"], "J": [3] * 4, "Pts": [9, 6, 9, 6], "Diff": [3, 1, 3, 1],
        "BP": [5] * 4, "BC": [2] * 4, "team_id": [None] * 4})
    for ids in ((None, None), (7, None)):
        event = {"id": -1, "home": "D", "away": "A", "home_id": ids[0], "away_id": ids[1],
                 "date": datetime(2027, 3, 6, 19)}
        table = compose(event, None, None, {}, standings, pd.DataFrame(), None, None)["standings"]
        assert list(table["Équipe"]) == ["A", "D"], table
        assert list(table["Groupe"]) == ["Eastern", "Western"]
        assert list(table["Pos"]) == [1, 2]


def test_tableau_de_bord_aide_du_classement_remise_a_zero(qapp, window):
    """La mention « calculé » ne reste pas quand le classement suivant est publié, ni au-dessus d'une table vide."""
    from footapp.ui.state import Context

    w, _, crashes = window
    dashboard = w.page("dashboard")
    league = w.state.standings
    w.state._on_standings(_conference_standings(10))
    w.state._on_standings(league)
    assert dashboard.table_hint.text() == "top 8"
    w.state._on_standings(_conference_standings(10))
    w.state.set_context(Context(w.state.ctx.ut, 1, w.state.ctx.competition, "saison sans données"))
    assert dashboard.table_hint.text() == "top 8"
    wait_idle(qapp, w)
    assert not crashes, crashes


def test_tableau_de_bord_le_tri_choisi_survit_au_changement_de_saison(qapp, window):
    from PySide6.QtCore import Qt

    from footapp.ui.state import Context

    w, _, crashes = window
    dashboard = w.page("dashboard")
    ctx, league = w.state.ctx, w.state.standings
    column = list(dashboard.table.model_.dataframe().columns).index("Diff")
    dashboard.table.sortByColumn(column, Qt.SortOrder.AscendingOrder)
    w.state.set_context(Context(ctx.ut, 1, ctx.competition, "saison sans données"))
    wait_idle(qapp, w)
    w.state._on_standings(league)
    header = dashboard.table.horizontalHeader()
    assert (header.sortIndicatorSection(), header.sortIndicatorOrder()) == (column, Qt.SortOrder.AscendingOrder)
    assert not crashes, crashes


def test_tableau_de_bord_classement_en_echec_rien_de_l_ancienne_competition(qapp, window):
    """Toutes les sources en échec : ni le classement ni les joueurs suivis de la compétition précédente."""
    from footapp.api.sofascore import ApiError
    from footapp.ui.state import Context

    def fail(*args, **kwargs):
        raise ApiError("indisponible (test)")

    w, _, crashes = window
    dashboard = w.page("dashboard")
    w.state.toggle_follow(int(w.state.players.iloc[0]["player_id"]), "Suivi", "Équipe")
    assert not dashboard.watch_table.model_.dataframe().empty
    w.state.data.standings = fail
    w.state.data.player_season_stats = fail
    ctx = w.state.ctx
    try:
        w.state.set_context(Context(ctx.ut, 1, ctx.competition, "en échec"))
        wait_idle(qapp, w)
        assert dashboard.table.model_.dataframe().empty
        assert dashboard.watch_table.model_.dataframe().empty
    finally:
        w.state.toggle_follow(next(iter(w.state.watchlist())), "Suivi", "Équipe")
    assert not crashes, crashes


def test_tableau_de_bord_logos_effaces_au_changement_de_competition(qapp, window):
    from PySide6.QtGui import QPixmap

    from footapp.ui.state import Context

    w, _, crashes = window
    cards = w.page("dashboard").leaders
    pixmap = QPixmap(18, 18)
    pixmap.fill()
    w.state.logo = lambda kind, obj_id, size=18: pixmap
    cards[0]._refresh_logos()
    assert not cards[0].rows[0][1].pixmap().isNull()
    ctx = w.state.ctx
    w.state.set_context(Context(ctx.ut, 1, ctx.competition, "saison sans données"))
    assert all(logo.pixmap().isNull() for card in cards for _, logo, _, _ in card.rows)
    wait_idle(qapp, w)
    cards[0]._refresh_logos()  # une image qui arrive plus tard redessine les logos
    assert all(logo.pixmap().isNull() for card in cards for _, logo, _, _ in card.rows)
    assert not crashes, crashes


def test_tableau_de_bord_saison_sans_xg(qapp, window):
    """MLS 2015 et 2020 : Sofascore ne publie pas les xG. Pas d'erreur, et pas de « 0.0 » inventé."""
    import numpy as np

    w, errors, crashes = window
    dashboard = w.page("dashboard")
    w.state._on_players(w.state.players.assign(expectedGoals=np.nan))
    assert dashboard.k_xg.value.text() == "—" and dashboard.k_xg.sub.text() == "xG non publiés"
    assert dashboard.k_players.value.text() != "—"
    assert not crashes and not errors, (crashes, errors)


def test_avant_match_secours_sans_identifiants_pas_les_chiffres_d_un_autre_club():
    """Classement Understat : sans identifiants, l'index des équipes du modèle n'a qu'une clé vide. Les xPts de la
    ligne viennent du même nom d'équipe, jamais du club rangé sous cette clé."""
    from datetime import datetime

    import pandas as pd

    from footapp.ui.pages.prematch import compose

    standings = pd.DataFrame({
        "Pos": [1, 2, 3], "Équipe": ["A", "B", "C"], "J": [2] * 3, "Pts": [6, 3, 0], "Diff": [2, 0, -2],
        "BP": [3] * 3, "BC": [1] * 3, "team_id": [None] * 3})
    tm = pd.DataFrame([{"date": datetime(2026, 9, day), "team": team, "opponent": "?", "venue": "Dom.",
                        "gf": 1, "ga": 1, "pts": 1, "result": "N", "xg": xg, "xga": 1.0, "xpts": xg, "npxg": xg,
                        "npxga": 1.0, "ppda_att": None, "ppda_def": None, "oppda_att": None, "oppda_def": None,
                        "deep": None, "deep_allowed": None}
                       for day in (1, 8) for team, xg in (("A", 0.5), ("B", 1.0), ("C", 2.5))])
    tm[["ppda_att", "ppda_def", "oppda_att", "oppda_def"]] = float("nan")
    event = {"id": -1, "home": "A", "away": "B", "home_id": 7, "away_id": None, "date": datetime(2026, 9, 20)}
    c = compose(event, None, tm, {None: "C"}, standings, pd.DataFrame(), None, None)
    assert list(c["standings"]["Équipe"]) == ["A", "B"]
    assert list(c["standings"]["xPts"]) == [1.0, 2.0] and list(c["standings"]["Rang xPts"]) == [3, 2]
    assert c["pred"] is None  # équipes non identifiées : pas de pronostic avec le modèle d'un autre club
