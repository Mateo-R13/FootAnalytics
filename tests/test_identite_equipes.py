"""Identité des équipes : un club absent du classement (tours préliminaires des coupes d'Europe) ne doit jamais
prendre celle d'un club qui y figure, et inversement."""
import pandas as pd

from footapp.data import FootData
from footapp.ui.state import AppState


class State:
    """Les seules données dont AppState a besoin pour nommer les équipes."""

    team_logo_ids = AppState.team_logo_ids
    model_team_names = AppState.model_team_names

    def __init__(self, standings: dict, team_matches: pd.DataFrame):
        self.standings = pd.DataFrame({"Équipe": list(standings), "team_id": list(standings.values())})
        self.team_matches = team_matches


def matches(teams: dict) -> pd.DataFrame:
    """Lignes de matchs : {équipe: team_id}, ou {équipe: None} pour une source sans identifiants."""
    df = pd.DataFrame({"team": list(teams)})
    if any(tid is not None for tid in teams.values()):
        df["team_id"] = list(teams.values())
    return df


def test_matchs_sofascore_portent_l_identifiant_de_l_equipe():
    event = {"id": 1, "startTimestamp": 1_790_000_000, "status": {"type": "finished", "description": ""},
             "homeTeam": {"id": 11, "name": "H"}, "awayTeam": {"id": 22, "name": "A"},
             "homeScore": {"current": 1}, "awayScore": {"current": 0}}
    pages = {"/rounds": {"rounds": [{"round": 1}]}, "/events/round/1": {"events": [event]}}

    class Fake:
        def get(self, path, ttl=3600, permanent=False, slim=None):
            return next((v for k, v in pages.items() if path.endswith(k)), None)

    tm = FootData(Fake()).team_matches(7, 1)
    assert dict(zip(tm["team"], tm["team_id"], strict=True)) == {"H": 11, "A": 22}


def test_clubs_des_tours_preliminaires_ne_prennent_pas_l_identite_d_un_qualifie():
    """Ligue des champions 26/27 : « FC Drita » ressemblait assez à « Real Madrid » pour le remplacer."""
    standings = {"Real Madrid": 1, "Arsenal": 2, "AS Roma": 3}
    state = State(standings, matches({"Real Madrid": 1, "Arsenal": 2, "AS Roma": 3, "FC Drita": 4,
                                      "Atert Bissen": 5, "Riga FC": 6}))
    _, by_id = state.model_team_names()
    assert by_id == {1: "Real Madrid", 2: "Arsenal", 3: "AS Roma", 4: "FC Drita", 5: "Atert Bissen", 6: "Riga FC"}
    assert state.team_logo_ids(["FC Drita", "Real Madrid"])["FC Drita"] == 4


def test_qualifie_qui_n_a_pas_encore_joue():
    """Avant la première journée, le classement contient des clubs sans aucun match : personne ne prend leur place."""
    state = State({"Real Madrid": 1, "Arsenal": 2}, matches({"FC Drita": 4, "Atert Bissen": 5}))
    _, by_id = state.model_team_names()
    assert by_id[1] == "Real Madrid" and by_id[2] == "Arsenal"
    assert by_id[4] == "FC Drita" and by_id[5] == "Atert Bissen"


def test_autre_source_le_rapprochement_par_nom_ne_reprend_pas_une_equipe_reconnue():
    """Sans identifiants (Understat, ESPN) : les noms différents sont rapprochés, mais jamais d'une équipe déjà
    reconnue sous son nom exact."""
    standings = {"Arsenal": 1, "Olympique de Marseille": 2, "Lens": 3}
    state = State(standings, matches({"Arsenal": None, "Marseille": None, "Arsenal Tula": None}))
    _, by_id = state.model_team_names()
    assert by_id[1] == "Arsenal" and by_id[2] == "Marseille" and by_id[3] == "Lens"


def test_identifiants_vides_ignores():
    state = State({"A": None, "B": None}, matches({"A": None, "B": None}))
    assert state.model_team_names()[1] == {}
