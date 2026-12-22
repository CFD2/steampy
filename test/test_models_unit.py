from unittest import TestCase

from steampy.models import Asset, GameOptions


class TestGameOptions(TestCase):
    def test_app_and_context_ids(self):
        ids = {game.name: (game.app_id, game.context_id) for game in GameOptions}
        self.assertEqual(
            ids,
            {
                'STEAM': (753, '6'),
                'DOTA2': (570, '2'),
                'CS': (730, '2'),
                'TF2': (440, '2'),
                'PUBG': (578080, '2'),
                'RUST': (252490, '2'),
            },
        )

    def test_lookup_by_app_id(self):
        self.assertIs(GameOptions(730), GameOptions.CS)
        with self.assertRaises(ValueError):
            GameOptions(999)

    def test_asset_to_dict(self):
        self.assertEqual(
            Asset('10', GameOptions.STEAM, 3).to_dict(),
            {'appid': 753, 'contextid': '6', 'amount': 3, 'assetid': '10'},
        )
