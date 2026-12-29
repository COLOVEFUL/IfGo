"""只评估刚落下的真人一手。一选和实战的胜率、目差均按落子方计算。"""

import math

from ifgo import settings
from ifgo.analysis_queue import EngineError, short_analysis
from ifgo.rules import BLACK


def _expired():
    raise EngineError(code="engine.exited")


async def assess(state, game, moves):
    color, played = moves[-1]
    unavailable = {"played": played}
    try:
        manager = state.engine
        engine = await manager.ensure_started()
        visits = settings.HINT_VISITS if engine.is_gpu else settings.HINT_VISITS_CPU

        async def evaluate(prefix, side):
            if manager.engine is not engine:
                _expired()
            result = await short_analysis(
                engine,
                prefix,
                queries=state.queries,
                scope=("teaching", game.id),
                to_move=side,
                size=game.cfg.size,
                komi=game.cfg.komi,
                max_visits=visits,
            )
            if manager.engine is not engine or result.to_move != side:
                _expired()
            return result

        prior = await evaluate(moves[:-1], color)
        if prior.top_is_pass:
            best, win, lead = None, prior.pass_winrate_black, prior.pass_score_lead_black
        else:
            top = next((x for x in prior.best_moves if x.get("order") == 0), None)
            if top is None:
                return unavailable
            best, win, lead = top["point"], top["winrate_black"], top["score_lead_black"]
        if best == played:
            return None
        after = await evaluate(moves, game.to_play)
        if (
            not all(
                math.isfinite(v) for v in [win, lead, after.winrate_black, after.score_lead_black]
            )
            or not 0 <= win <= 1
            or not 0 <= after.winrate_black <= 1
        ):
            return unavailable
        sign = 1 if color == BLACK else -1
        loss = round(max(0.0, sign * (lead - after.score_lead_black)), 8)
        delta = round(max(0.0, sign * (win - after.winrate_black) * 100), 8)
        if loss >= 5 or delta >= 15:
            return {
                "played": played,
                "best": best,
                "loss": loss,
                "win_loss": delta,
                "visits": visits,
                "model": engine.model.name,
            }
        return None
    except (EngineError, TypeError, ValueError, KeyError, TimeoutError):
        return unavailable
