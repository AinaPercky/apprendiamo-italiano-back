from sqlalchemy import Column, ForeignKey, Integer, Text,Float, TIMESTAMP, String, inspect, Boolean, DateTime, Table, UniqueConstraint, Numeric, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import relationship
from .database import Base
import os
from datetime import datetime

# Table d'association Many-to-Many entre Decks et Cards
deck_cards = Table(
    'deck_cards',
    Base.metadata,
    Column('deck_pk', Integer, ForeignKey('decks.deck_pk', ondelete='CASCADE'), primary_key=True),
    Column('card_pk', Integer, ForeignKey('cards.card_pk', ondelete='CASCADE'), primary_key=True)
)

class Deck(Base):
    __tablename__ = "decks"

    deck_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    id_json = Column(Text, unique=True, nullable=False)
    name = Column(Text, nullable=False)
    total_correct = Column(Integer, default=0)
    total_attempts = Column(Integer, default=0)
    created_by = Column(Integer, ForeignKey("users.user_pk", ondelete="SET NULL"), nullable=True, index=True)
    visibility = Column(String(24), nullable=False, default="global", server_default="global", index=True)
    description = Column(Text, nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)
    archived_at = Column(DateTime(timezone=True), nullable=True)

    # Relation Many-to-Many
    cards = relationship("Card", secondary=deck_cards, back_populates="decks")


class Card(Base):
    __tablename__ = "cards"

    card_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    id_json = Column(Text, unique=True, nullable=False)
    
    # deck_pk devient optionnel car la relation est gérée par deck_cards
    # On le garde pour compatibilité temporaire
    deck_pk = Column(Integer, ForeignKey("decks.deck_pk", ondelete="CASCADE"), nullable=True)
    
    front = Column(Text, nullable=False)
    back = Column(Text, nullable=False)
    pronunciation = Column(Text, nullable=True)
    image = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False)
    next_review = Column(TIMESTAMP(timezone=True), nullable=False)
    box = Column(Integer, default=0)
    
    # === NOUVEAUX CHAMPS (2026-02-11) ===
    explanation_it = Column(Text, nullable=True)
    translation_en = Column(Text, nullable=True)
    translation_de = Column(Text, nullable=True)
    translation_mg = Column(Text, nullable=True)
    example = Column(Text, nullable=True)
    
    # === NOUVEAU : Algorithme Anki ===
    easiness = Column(Float, nullable=False, default=2.5)
    interval = Column(Integer, nullable=False, default=0)
    consecutive_correct = Column(Integer, nullable=False, default=0)
    last_reviewed_at = Column(DateTime(timezone=True), nullable=True)

    # === Gestion intelligente du type tags selon le dialecte ===
    # PostgreSQL → ARRAY(Text) (vrai tableau, indexable, rapide)
    # SQLite → Text avec JSON sérialisé (compatibilité tests)
    if os.getenv("TESTING") or (hasattr(inspect, 'current_engine') and inspect.current_engine.dialect.name == "sqlite"):
        tags = Column(Text, nullable=False, server_default="[]")  # SQLite
    else:
        tags = Column(ARRAY(Text), nullable=False, server_default="{}")  # PostgreSQL

    # Relation Many-to-Many
    decks = relationship("Deck", secondary=deck_cards, back_populates="cards")
    audio = relationship(
        "CardAudio",
        back_populates="card",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    
    # Ancienne relation (pour compatibilité, pointe vers le deck "principal" si deck_pk est rempli)
    # Note: cela peut être source de confusion si le deck_pk n'est pas synchronisé avec deck_cards
    # deck = relationship("Deck", back_populates="cards") # On commente ou retire car conflit avec 'decks' et 'cards'



class CardAudio(Base):
    """Prononciation temporairement stockée en Data URI/base64 dans PostgreSQL.

    Le champ ``audio_data`` pourra être remplacé ultérieurement par une URL
    externe sans changer la relation entre la carte et son fichier audio.
    """
    __tablename__ = "card_audio"

    audio_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    card_pk = Column(
        Integer,
        ForeignKey("cards.card_pk", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    filename = Column(String(255), nullable=True)
    content_type = Column(String(64), nullable=False, default="audio/mpeg")
    size_bytes = Column(Integer, nullable=False)
    audio_data = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    card = relationship("Card", back_populates="audio")

    @property
    def audio_url(self) -> str:
        return f"/cards/{self.card_pk}/audio"


class CardPublicQRLink(Base):
    """Lien de consultation publique révoquable pour une flashcard imprimée.

    Le jeton brut n'est jamais stocké : seule son empreinte SHA-256 est
    conservée. La signature HMAC présente dans l'URL est contrôlée avant toute
    recherche en base.
    """
    __tablename__ = "card_public_qr_links"

    qr_link_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    card_pk = Column(
        Integer,
        ForeignKey("cards.card_pk", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(
        Integer,
        ForeignKey("users.user_pk", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    card = relationship("Card")


class User(Base):
    __tablename__ = "users"

    user_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    email = Column(String, unique=True, nullable=False, index=True)
    username = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=True)  # Nullable pour les utilisateurs Google
    
    # Informations Google OAuth
    google_id = Column(String, unique=True, nullable=True, index=True)
    google_email = Column(String, nullable=True)
    google_picture = Column(String, nullable=True)
    
    # Informations profil
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    profile_picture = Column(String, nullable=True)
    bio = Column(Text, nullable=True)
    
    # Statut et permissions
    is_active = Column(Boolean, default=True, index=True)
    role = Column(String(32), nullable=False, default="etudiant", server_default="etudiant", index=True)
    is_verified = Column(Boolean, default=False)
    verification_token = Column(String, nullable=True)
    
    # Données de performance
    total_score = Column(Integer, default=0)
    total_cards_learned = Column(Integer, default=0)
    total_cards_reviewed = Column(Integer, default=0)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    last_login = Column(DateTime, nullable=True)
    
    # Relations
    decks = relationship("UserDeck", back_populates="user", cascade="all, delete-orphan")
    scores = relationship("UserScore", back_populates="user", cascade="all, delete-orphan")
    audio_records = relationship("UserAudio", back_populates="user", cascade="all, delete-orphan")

    @property
    def full_name(self) -> str:
        """Retourne le nom complet de l'utilisateur ou son nom d'utilisateur."""
        if self.first_name and self.last_name:
            return f"{self.first_name} {self.last_name}"
        return self.first_name or self.last_name or self.username or ""


class UserDeck(Base):
    """Association entre utilisateurs et decks (flashcards)"""
    __tablename__ = "user_decks"
    __table_args__ = (
        UniqueConstraint("user_pk", "deck_pk", name="uq_user_decks_user_deck"),
    )

    user_deck_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    user_pk = Column(Integer, ForeignKey("users.user_pk", ondelete="CASCADE"), nullable=False, index=True)
    deck_pk = Column(Integer, ForeignKey("decks.deck_pk", ondelete="CASCADE"), nullable=False, index=True)
    
    # Statistiques utilisateur pour ce deck
    correct_count = Column(Integer, default=0)
    attempt_count = Column(Integer, default=0)
    cards_mastered = Column(Integer, default=0)
    
    # Timestamps
    added_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_studied = Column(DateTime, nullable=True)
    
    mastered_cards = Column(Integer, nullable=False, default=0)
    learning_cards = Column(Integer, nullable=False, default=0)
    review_cards = Column(Integer, nullable=False, default=0)

    total_points = Column(Integer, nullable=False, default=0)
    total_attempts = Column(Integer, nullable=False, default=0)
    successful_attempts = Column(Integer, nullable=False, default=0)

    points_frappe = Column(Integer, nullable=False, default=0)
    points_association = Column(Integer, nullable=False, default=0)
    points_qcm = Column(Integer, nullable=False, default=0)
    points_classique = Column(Integer, nullable=False, default=0)  # Jusqu'à 100%
    
    user = relationship("User", back_populates="decks")
    deck = relationship("Deck")


class UserScore(Base):
    """Historique des scores utilisateur"""
    __tablename__ = "user_scores"

    score_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    user_pk = Column(Integer, ForeignKey("users.user_pk", ondelete="CASCADE"), nullable=False, index=True)
    deck_pk = Column(Integer, ForeignKey("decks.deck_pk", ondelete="CASCADE"), nullable=True, index=True)
    card_pk = Column(Integer, ForeignKey("cards.card_pk", ondelete="CASCADE"), nullable=True, index=True)
    
    # Score et performance
    score = Column(Integer, nullable=False)
    is_correct = Column(Boolean, nullable=False)
    time_spent = Column(Integer, nullable=True)  # en secondes
    quiz_type = Column(String, nullable=False, default="classique")  # Type de quiz: frappe, association, qcm, classique
    
    # Timestamp
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    
    user = relationship("User", back_populates="scores")
    deck = relationship("Deck")
    card = relationship("Card")


class UserAudio(Base):
    """Enregistrements audio des utilisateurs"""
    __tablename__ = "user_audio"

    audio_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    user_pk = Column(Integer, ForeignKey("users.user_pk", ondelete="CASCADE"), nullable=False, index=True)
    card_pk = Column(Integer, ForeignKey("cards.card_pk", ondelete="CASCADE"), nullable=True, index=True)
    
    # Informations audio
    filename = Column(String, nullable=False)
    audio_url = Column(String, nullable=False)
    duration = Column(Integer, nullable=True)  # en secondes
    quality_score = Column(Integer, nullable=True)  # Score de qualité (0-100)
    
    # Metadata
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    
    user = relationship("User", back_populates="audio_records")
    card = relationship("Card")


class AudioItem(Base):
    __tablename__ = "audio_items"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, index=True, nullable=False)
    text = Column(String, nullable=False)
    filename = Column(String, nullable=False)
    # Données MP3 persistées en Data URI pour les déploiements serverless.
    # Nullable afin de préserver les anciens enregistrements créés avant cette migration.
    audio_data = Column(Text, nullable=True)
    category = Column(String, index=True, nullable=False)
    language = Column(String, default='it')
    ipa = Column(String, nullable=True)
    created_by = Column(Integer, ForeignKey("users.user_pk", ondelete="SET NULL"), nullable=True, index=True)
    deck_pk = Column(Integer, ForeignKey("decks.deck_pk", ondelete="SET NULL"), nullable=True, index=True)
    visibility = Column(String(24), nullable=False, default="global", server_default="global", index=True)
    description = Column(Text, nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)


class Order(Base):
    __tablename__ = "orders"

    order_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    user_pk = Column(Integer, ForeignKey("users.user_pk", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(32), nullable=False, default="pending_payment", server_default="pending_payment", index=True)
    admin_note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class OrderItem(Base):
    __tablename__ = "order_items"

    order_item_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    order_pk = Column(Integer, ForeignKey("orders.order_pk", ondelete="CASCADE"), nullable=False, index=True)
    target_type = Column(String(24), nullable=False, index=True)
    target_id = Column(Integer, nullable=True, index=True)
    duration_code = Column(String(16), nullable=False)
    status = Column(String(24), nullable=False, default="pending", server_default="pending", index=True)
    price_snapshot = Column(Numeric(10, 2), nullable=True)
    activated_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


class Subscription(Base):
    __tablename__ = "subscriptions"

    subscription_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    user_pk = Column(Integer, ForeignKey("users.user_pk", ondelete="CASCADE"), nullable=False, index=True)
    product_type = Column(String(24), nullable=False, index=True)
    product_id = Column(Integer, nullable=True, index=True)
    start_at = Column(DateTime(timezone=True), nullable=False, index=True)
    end_at = Column(DateTime(timezone=True), nullable=False, index=True)
    status = Column(String(24), nullable=False, default="active", server_default="active", index=True)
    origin = Column(String(32), nullable=False)
    order_item_pk = Column(Integer, ForeignKey("order_items.order_item_pk", ondelete="SET NULL"), nullable=True, index=True)
    activated_by = Column(Integer, ForeignKey("users.user_pk", ondelete="SET NULL"), nullable=True, index=True)
    admin_note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)


class Notification(Base):
    __tablename__ = "notifications"

    notification_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    admin_id = Column(Integer, ForeignKey("users.user_pk", ondelete="CASCADE"), nullable=True, index=True)
    order_pk = Column(Integer, ForeignKey("orders.order_pk", ondelete="CASCADE"), nullable=True, index=True)
    kind = Column(String(48), nullable=False, default="order_created")
    read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False, index=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    audit_log_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    actor_user_pk = Column(Integer, ForeignKey("users.user_pk", ondelete="SET NULL"), nullable=True, index=True)
    action = Column(String(64), nullable=False, index=True)
    entity_type = Column(String(32), nullable=False, index=True)
    entity_id = Column(Integer, nullable=True, index=True)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False, index=True)


class CardPerformance(Base):
    """Performances et état de révision propres à un utilisateur et une carte."""
    __tablename__ = "card_performance"
    __table_args__ = (
        UniqueConstraint("user_pk", "card_pk", name="uq_card_performance_user_card"),
    )

    performance_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    user_pk = Column(Integer, ForeignKey("users.user_pk", ondelete="CASCADE"), nullable=False, index=True)
    card_pk = Column(Integer, ForeignKey("cards.card_pk", ondelete="CASCADE"), nullable=False, index=True)
    deck_pk = Column(Integer, ForeignKey("decks.deck_pk", ondelete="CASCADE"), nullable=False, index=True)
    
    # Statistiques de performance
    correct_count = Column(Integer, default=0, nullable=False)
    incorrect_count = Column(Integer, default=0, nullable=False)
    total_attempts = Column(Integer, default=0, nullable=False)
    
    # Score pour la priorisation : (incorrect_count * 2) - correct_count
    # Plus le score est élevé, plus la carte doit être révisée
    priority_score = Column(Float, default=0.0, nullable=False)

    # État Anki individuel : ne jamais stocker ces valeurs dans la carte partagée.
    easiness = Column(Float, nullable=False, default=2.5, server_default="2.5")
    interval = Column(Integer, nullable=False, default=0, server_default="0")
    consecutive_correct = Column(Integer, nullable=False, default=0, server_default="0")
    next_review = Column(DateTime, nullable=False, default=datetime.utcnow, server_default=func.now())
    box = Column(Integer, nullable=False, default=0, server_default="0")
    
    # Timestamps
    last_reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    # Relations
    user = relationship("User")
    card = relationship("Card")
    deck = relationship("Deck")


class QuizSession(Base):
    """Historique des sessions de quiz pour éviter les répétitions jusqu'à ce que toutes les cartes soient vues"""
    __tablename__ = "quiz_sessions"

    session_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    user_pk = Column(Integer, ForeignKey("users.user_pk", ondelete="CASCADE"), nullable=False, index=True)
    deck_pk = Column(Integer, ForeignKey("decks.deck_pk", ondelete="CASCADE"), nullable=False, index=True)
    
    # Configuration du quiz
    card_count = Column(Integer, nullable=False)  # Nombre de cartes dans ce quiz
    quiz_type = Column(String, nullable=False, default="classique")
    
    # État du cycle
    cycle_number = Column(Integer, default=1, nullable=False)  # Quel cycle de révision (1, 2, 3...)
    
    # Cartes utilisées (stockées en JSON array d'IDs)
    used_card_pks = Column(Text, nullable=False)  # JSON array: [1, 5, 12, ...]
    
    # Résultats
    correct_count = Column(Integer, default=0)
    total_questions = Column(Integer, default=0)
    
    # Timestamps
    started_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime, nullable=True)
    
    # Relations
    user = relationship("User")
    deck = relationship("Deck")


# ============================================================================
# CONJUGAISONS ITALIENNES — corpus local, sans service externe à l’exécution
# ============================================================================
class ItalianVerb(Base):
    __tablename__ = "italian_verbs"

    verb_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    infinitive = Column(String(160), nullable=False, unique=True, index=True)
    normalized_infinitive = Column(String(160), nullable=False, unique=True, index=True)
    category = Column(String(64), nullable=False, default="Actions", index=True)
    grammar_category = Column(String(64), nullable=False, default="Verbes irréguliers", index=True)
    translation_fr = Column(String(160), nullable=True)
    translation_en = Column(String(160), nullable=True)
    source_record_id = Column(String(64), nullable=True)
    source_name = Column(String(160), nullable=False, default="leandrobhbr/coniugazione")
    source_url = Column(Text, nullable=False)
    source_license = Column(String(32), nullable=False, default="MIT")
    source_checksum = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    conjugations = relationship(
        "ItalianConjugation",
        back_populates="verb",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class ItalianConjugation(Base):
    __tablename__ = "italian_conjugations"
    __table_args__ = (
        UniqueConstraint("verb_pk", "mood", "tense", name="uq_italian_conjugation_verb_mood_tense"),
    )

    conjugation_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    verb_pk = Column(Integer, ForeignKey("italian_verbs.verb_pk", ondelete="CASCADE"), nullable=False, index=True)
    mood = Column(String(64), nullable=False, index=True)
    tense = Column(String(80), nullable=False, index=True)
    mood_order = Column(Integer, nullable=False, default=99)
    tense_order = Column(Integer, nullable=False, default=99)
    source_conjugation_id = Column(String(64), nullable=True)
    raw_italian = Column(Text, nullable=False)
    raw_portuguese = Column(Text, nullable=True)
    is_featured = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    verb = relationship("ItalianVerb", back_populates="conjugations")
    forms = relationship(
        "ItalianConjugationForm",
        back_populates="conjugation",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class ItalianConjugationForm(Base):
    __tablename__ = "italian_conjugation_forms"
    __table_args__ = (
        UniqueConstraint("conjugation_pk", "person_order", name="uq_italian_conjugation_form_position"),
    )

    form_pk = Column(Integer, primary_key=True, autoincrement=True, index=True)
    conjugation_pk = Column(
        Integer,
        ForeignKey("italian_conjugations.conjugation_pk", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    person_order = Column(Integer, nullable=False)
    person_label = Column(String(48), nullable=True)
    form_text = Column(Text, nullable=False, index=True)
    raw_line = Column(Text, nullable=True)

    conjugation = relationship("ItalianConjugation", back_populates="forms")


class OAuthAuthorizationCode(Base):
    """Short-lived, one-time PKCE code; only its SHA-256 hash is persisted."""
    __tablename__ = "oauth_authorization_codes"

    code_pk = Column(Integer, primary_key=True, autoincrement=True)
    code_hash = Column(String(64), nullable=False, unique=True)
    user_pk = Column(Integer, ForeignKey("users.user_pk", ondelete="CASCADE"), nullable=False, index=True)
    client_code = Column(String(64), nullable=False, index=True)
    redirect_uri = Column(Text, nullable=False)
    code_challenge = Column(String(128), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
