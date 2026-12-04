"""Tests unitaires du contrôle cryptographique des liens QR publics."""

import unittest
from unittest.mock import AsyncMock, MagicMock

from app import crud_public_card_qr


class PublicCardQRSignatureTests(unittest.TestCase):
    def test_valid_signature_is_accepted(self):
        token = "un-jeton-opaque-de-test"
        signature = crud_public_card_qr._sign_token(token)
        self.assertTrue(crud_public_card_qr._valid_signature(token, signature))

    def test_modified_signature_is_rejected(self):
        token = "un-jeton-opaque-de-test"
        signature = crud_public_card_qr._sign_token(token)
        altered = ("0" if signature[-1] != "0" else "1")
        self.assertFalse(crud_public_card_qr._valid_signature(token, signature[:-1] + altered))

    def test_signature_cannot_be_reused_for_another_token(self):
        signature = crud_public_card_qr._sign_token("carte-a")
        self.assertFalse(crud_public_card_qr._valid_signature("carte-b", signature))


class PublicCardQRAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    async def test_teacher_owned_card_ids_include_many_to_many_and_legacy_links(self):
        db = MagicMock()
        association_result = MagicMock()
        association_result.scalars.return_value.all.return_value = [10, 11]
        legacy_result = MagicMock()
        legacy_result.scalars.return_value.all.return_value = [11, 12]
        db.execute = AsyncMock(side_effect=[association_result, legacy_result])

        owned = await crud_public_card_qr._teacher_owned_card_ids(db, [10, 11, 12], 7)

        self.assertEqual(owned, {10, 11, 12})
        self.assertEqual(db.execute.await_count, 2)

    async def test_teacher_owned_card_ids_empty_input_does_not_query_database(self):
        db = MagicMock()
        db.execute = AsyncMock()

        owned = await crud_public_card_qr._teacher_owned_card_ids(db, [], 7)

        self.assertEqual(owned, set())
        db.execute.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
