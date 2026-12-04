# app/crud_quiz.py
"""
CRUD pour le système de quiz adaptatif intelligent.

Implémente:
1. Sélection aléatoire sans répétition pour le premier cycle
2. Exclusion des cartes déjà vues jusqu'à épuisement du deck
3. Réinitialisation intelligente avec priorisation basée sur les performances
4. Système de scoring: (incorrect_count * 2) - correct_count
"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func, or_, exists
from sqlalchemy.orm import joinedload
from . import models
from .core.anki import anki_review
from typing import List, Tuple, Optional
from datetime import datetime
import json
import random


async def card_belongs_to_deck(
    db: AsyncSession,
    card_pk: int,
    deck_pk: int,
) -> bool:
    """Vérifie le lien carte/deck via l'association actuelle ou le champ legacy."""
    association_exists = exists(
        select(1).select_from(models.deck_cards).where(
            and_(
                models.deck_cards.c.deck_pk == deck_pk,
                models.deck_cards.c.card_pk == models.Card.card_pk,
            )
        )
    )
    stmt = select(models.Card.card_pk).where(
        and_(
            models.Card.card_pk == card_pk,
            or_(models.Card.deck_pk == deck_pk, association_exists),
        )
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none() is not None


# ============================================================================
# GESTION DES PERFORMANCES PAR CARTE
# ============================================================================

async def get_or_create_card_performance(
    db: AsyncSession,
    user_pk: int,
    card_pk: int,
    deck_pk: int
) -> models.CardPerformance:
    """Récupère ou crée un enregistrement de performance pour une carte"""
    stmt = select(models.CardPerformance).where(
        and_(
            models.CardPerformance.user_pk == user_pk,
            models.CardPerformance.card_pk == card_pk
        )
    )
    result = await db.execute(stmt)
    performance = result.scalar_one_or_none()
    
    if not performance:
        performance = models.CardPerformance(
            user_pk=user_pk,
            card_pk=card_pk,
            deck_pk=deck_pk,
            correct_count=0,
            incorrect_count=0,
            total_attempts=0,
            priority_score=0.0,
            easiness=2.5,
            interval=0,
            consecutive_correct=0,
            next_review=datetime.utcnow(),
            box=0
        )
        db.add(performance)
        await db.commit()
        await db.refresh(performance)
    
    return performance


async def update_card_performance(
    db: AsyncSession,
    user_pk: int,
    card_pk: int,
    deck_pk: int,
    is_correct: bool
) -> models.CardPerformance:
    """
    Met à jour les performances d'une carte après une réponse.
    Calcule le priority_score selon la formule: (incorrect * 2) - correct
    """
    performance = await get_or_create_card_performance(db, user_pk, card_pk, deck_pk)
    
    performance.total_attempts += 1
    if is_correct:
        performance.correct_count += 1
    else:
        performance.incorrect_count += 1
    
    # Calcul du score de priorisation
    performance.priority_score = (performance.incorrect_count * 2) - performance.correct_count
    performance.last_reviewed_at = datetime.utcnow()

    # === ÉTAT ANKI INDIVIDUEL ===
    # Les cartes sont des contenus partagés : leur état de révision ne doit
    # jamais être modifié par les réponses d'un utilisateur.
    grade = 3 if is_correct else 0
    anki_stats = anki_review(
        easiness=performance.easiness,
        interval=performance.interval,
        consecutive_correct=performance.consecutive_correct,
        grade=grade
    )
    performance.easiness = anki_stats["easiness"]
    performance.interval = anki_stats["interval"]
    performance.consecutive_correct = anki_stats["consecutive_correct"]
    performance.next_review = anki_stats["next_review"]

    if grade >= 2:
        performance.box += 1
    elif grade == 0:
        performance.box = 0

    # === UPDATE USER SCORE (POINTS) ===
    # Mise à jour des points dans UserDeck (10 points par bonne réponse)
    if is_correct:
        stmt_ud = select(models.UserDeck).where(
            and_(models.UserDeck.user_pk == user_pk, models.UserDeck.deck_pk == deck_pk)
        )
        result_ud = await db.execute(stmt_ud)
        user_deck = result_ud.scalar_one_or_none()
        
        if user_deck:
            user_deck.total_points += 10
            db.add(user_deck)
        else:
            # Créer le UserDeck s'il n'existe pas encore (cas rare mais possible)
            user_deck = models.UserDeck(
                user_pk=user_pk,
                deck_pk=deck_pk,
                total_points=10,
                attempt_count=1,
                correct_count=1,
                successful_attempts=1,
                total_attempts=1
            )
            db.add(user_deck)

    await db.commit()
    await db.refresh(performance)
    return performance


async def get_deck_performances(
    db: AsyncSession,
    user_pk: int,
    deck_pk: int
) -> List[models.CardPerformance]:
    """Récupère toutes les performances pour un deck donné"""
    stmt = (
        select(models.CardPerformance)
        .join(
            models.deck_cards,
            models.CardPerformance.card_pk == models.deck_cards.c.card_pk,
        )
        .options(joinedload(models.CardPerformance.card))
        .where(
            and_(
                models.CardPerformance.user_pk == user_pk,
                models.deck_cards.c.deck_pk == deck_pk,
            )
        )
    )
    result = await db.execute(stmt)
    return result.unique().scalars().all()


# ============================================================================
# LOGIQUE DE SÉLECTION DES CARTES
# ============================================================================

async def get_current_cycle_info(
    db: AsyncSession,
    user_pk: int,
    deck_pk: int
) -> Tuple[int, List[int]]:
    """
    Détermine le cycle actuel et les cartes déjà utilisées dans ce cycle.
    
    Returns:
        (cycle_number, used_card_pks)
    """
    # Récupérer toutes les cartes du deck
    stmt_total = (
        select(func.count(func.distinct(models.Card.card_pk)))
        .join(
            models.deck_cards,
            models.Card.card_pk == models.deck_cards.c.card_pk,
        )
        .where(models.deck_cards.c.deck_pk == deck_pk)
    )
    result_total = await db.execute(stmt_total)
    total_cards = result_total.scalar() or 0
    
    if total_cards == 0:
        return (1, [])
    
    # Récupérer les sessions de quiz pour ce deck
    stmt_sessions = select(models.QuizSession).where(
        and_(
            models.QuizSession.user_pk == user_pk,
            models.QuizSession.deck_pk == deck_pk
        )
    ).order_by(models.QuizSession.session_pk.desc())
    
    result_sessions = await db.execute(stmt_sessions)
    sessions = result_sessions.scalars().all()
    
    if not sessions:
        return (1, [])  # Premier cycle, aucune carte utilisée
    
    # Collecter toutes les cartes utilisées dans toutes les sessions
    all_used_cards = set()
    for session in sessions:
        try:
            used_pks = json.loads(session.used_card_pks)
            all_used_cards.update(used_pks)
        except (json.JSONDecodeError, TypeError):
            continue
    
    # Si toutes les cartes ont été utilisées, on réinitialise pour un nouveau cycle
    if len(all_used_cards) >= total_cards:
        # Calculer le cycle suivant
        max_cycle = max(s.cycle_number for s in sessions) if sessions else 0
        return (max_cycle + 1, [])  # Nouveau cycle, réinitialisation
    
    # Sinon, continuer le cycle actuel
    current_cycle = sessions[0].cycle_number if sessions else 1
    return (current_cycle, list(all_used_cards))


async def select_cards_for_quiz(
    db: AsyncSession,
    user_pk: int,
    deck_pk: int,
    card_count: int
) -> Tuple[List[models.Card], int, str]:
    """
    Sélectionne intelligemment les cartes pour un quiz.
    
    Logique:
    1. Premier cycle : sélection aléatoire sans répétition
    2. Cycles suivants : sélection pondérée basée sur les performances
    
    Returns:
        (selected_cards, cycle_number, message)
    """
    # Obtenir les cartes du deck
    stmt_cards = (
        select(models.Card)
        .join(
            models.deck_cards,
            models.Card.card_pk == models.deck_cards.c.card_pk,
        )
        .where(models.deck_cards.c.deck_pk == deck_pk)
    )
    result_cards = await db.execute(stmt_cards)
    all_cards = list(result_cards.scalars().all())
    
    if not all_cards:
        return ([], 1, "Ce deck ne contient aucune carte. Ajoutez des cartes pour lancer un quiz.")
    
    total_cards = len(all_cards)
    
    # Vérifier que card_count est valide
    if card_count > total_cards:
        card_count = total_cards
    
    # Déterminer le cycle et les cartes déjà utilisées (pour le message seulement)
    cycle_number, used_card_pks = await get_current_cycle_info(db, user_pk, deck_pk)
    
    # 1. Récupérer les performances de toutes les cartes (pour le score de priorité)
    performances = await get_deck_performances(db, user_pk, deck_pk)
    perf_dict = {p.card_pk: p for p in performances}
    
    # 2. Séparer les cartes en groupes de priorité
    now = datetime.utcnow()
    review_cards = [] # Cartes à revoir (next_review <= now)
    learning_new_cards = [] # Cartes en cours ou nouvelles (next_review > now)
    
    for card in all_cards:
        performance = perf_dict.get(card.card_pk)
        # Une carte jamais travaillée est une nouvelle carte pour cet utilisateur.
        if performance and performance.next_review <= now:
            review_cards.append(card)
        else:
            learning_new_cards.append(card)
            
    # 3. Sélectionner les cartes
    selected_cards = []
    
    # Priorité 1: Toutes les cartes à revoir (Review)
    # On prend toutes les cartes à revoir, puis on les mélange pour ne pas toujours avoir le même ordre
    random.shuffle(review_cards)
    
    cards_needed = card_count
    
    # Ajouter les cartes à revoir
    if len(review_cards) > 0:
        take_count = min(cards_needed, len(review_cards))
        selected_cards.extend(review_cards[:take_count])
        cards_needed -= take_count
        
    # Priorité 2: Cartes en cours ou nouvelles (Learning/New)
    if cards_needed > 0 and len(learning_new_cards) > 0:
        # Calculer les poids pour les cartes Learning/New
        card_weights = []
        for card in learning_new_cards:
            perf = perf_dict.get(card.card_pk)
            if perf:
                # Poids = 1 + max(priority_score, 0)
                # Les cartes difficiles ont un poids plus élevé
                weight = 1.0 + max(perf.priority_score, 0)
            else:
                # Cartes jamais vues : poids par défaut
                weight = 1.0
            
            card_weights.append((card, weight))
            
        # Sélection pondérée parmi les cartes Learning/New
        cards_list = [cw[0] for cw in card_weights]
        weights_list = [cw[1] for cw in card_weights]
        
        # Sélectionner le nombre de cartes restantes
        selected_from_learning = random.choices(
            cards_list,
            weights=weights_list,
            k=cards_needed
        )
        
        # Ajouter les cartes sélectionnées (en évitant les doublons, bien que peu probable ici)
        selected_cards.extend(selected_from_learning)
        
    # 4. Finalisation
    # Mélanger la sélection finale pour ne pas avoir Review en premier
    random.shuffle(selected_cards)
    
    # S'assurer qu'il n'y a pas de doublons (juste au cas où random.choices aurait des cartes en double)
    selected_unique = []
    seen_pks = set()
    for card in selected_cards:
        if card.card_pk not in seen_pks:
            selected_unique.append(card)
            seen_pks.add(card.card_pk)
            
    message = f"Quiz de {len(selected_unique)} cartes (Priorité: {len(review_cards)} à revoir)."
    
    return (selected_unique, cycle_number, message)


# ============================================================================
# GESTION DES SESSIONS DE QUIZ
# ============================================================================

async def create_quiz_session(
    db: AsyncSession,
    user_pk: int,
    deck_pk: int,
    card_count: int,
    quiz_type: str,
    selected_card_pks: List[int],
    cycle_number: int
) -> models.QuizSession:
    """Crée une nouvelle session de quiz"""
    session = models.QuizSession(
        user_pk=user_pk,
        deck_pk=deck_pk,
        card_count=card_count,
        quiz_type=quiz_type,
        cycle_number=cycle_number,
        used_card_pks=json.dumps(selected_card_pks),
        correct_count=0,
        total_questions=0,
        started_at=datetime.utcnow(),
        completed_at=None
    )
    
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


class QuizSessionAlreadyCompletedError(Exception):
    """Levée lorsqu'une session déjà finalisée est soumise une seconde fois."""


async def complete_quiz_session(
    db: AsyncSession,
    session_pk: int,
    correct_count: int,
    total_questions: int,
    user_pk: int
) -> Optional[models.QuizSession]:
    """Finalise uniquement une session appartenant à l'utilisateur authentifié.

    Le verrou de ligne garantit qu'une session ne peut créditer UserDeck qu'une
    seule fois, même si deux requêtes de finalisation arrivent simultanément.
    """
    if correct_count < 0 or total_questions < 0:
        raise ValueError("Les compteurs de réponses ne peuvent pas être négatifs")
    if correct_count > total_questions:
        raise ValueError(
            "Le nombre de réponses correctes ne peut pas dépasser le nombre total de questions"
        )

    stmt = (
        select(models.QuizSession)
        .where(
            and_(
                models.QuizSession.session_pk == session_pk,
                models.QuizSession.user_pk == user_pk,
            )
        )
        .with_for_update()
    )
    result = await db.execute(stmt)
    session = result.scalar_one_or_none()

    # Même réponse pour une session inexistante et une session appartenant
    # à un autre utilisateur afin de ne pas révéler son existence.
    if not session:
        return None

    if session.completed_at is not None:
        raise QuizSessionAlreadyCompletedError(
            "Cette session de quiz est déjà terminée"
        )

    session.correct_count = correct_count
    session.total_questions = total_questions
    session.completed_at = datetime.utcnow()

    stmt_user_deck = select(models.UserDeck).where(
        and_(
            models.UserDeck.user_pk == session.user_pk,
            models.UserDeck.deck_pk == session.deck_pk
        )
    )
    result_user_deck = await db.execute(stmt_user_deck)
    user_deck = result_user_deck.scalar_one_or_none()

    if not user_deck:
        user_deck = models.UserDeck(
            user_pk=session.user_pk,
            deck_pk=session.deck_pk,
            correct_count=0,
            attempt_count=0,
            cards_mastered=0,
            total_attempts=0,
            successful_attempts=0,
            total_points=0
        )
        db.add(user_deck)

    user_deck.attempt_count += total_questions
    user_deck.correct_count += correct_count
    user_deck.total_attempts += total_questions
    user_deck.successful_attempts += correct_count
    user_deck.last_studied = datetime.utcnow()

    await db.commit()
    await db.refresh(session)
    await db.refresh(user_deck)

    return session

async def get_user_quiz_sessions(
    db: AsyncSession,
    user_pk: int,
    deck_pk: Optional[int] = None,
    limit: int = 50
) -> List[models.QuizSession]:
    """Récupère l'historique des sessions de quiz d'un utilisateur"""
    stmt = select(models.QuizSession).where(
        models.QuizSession.user_pk == user_pk
    )
    
    if deck_pk:
        stmt = stmt.where(models.QuizSession.deck_pk == deck_pk)
    
    stmt = stmt.order_by(models.QuizSession.started_at.desc()).limit(limit)
    
    result = await db.execute(stmt)
    return result.scalars().all()
