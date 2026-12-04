from sqlalchemy import select, func
from sqlalchemy.orm import joinedload
from sqlalchemy.ext.asyncio import AsyncSession
from . import crud_access, models, schemas
from .security import hash_password, verify_password
from datetime import datetime


async def card_exists(db: AsyncSession, card_pk: int) -> bool:
    """Vérifie l'existence d'une carte pour les anciens scores sans deck."""
    result = await db.execute(
        select(models.Card.card_pk).where(models.Card.card_pk == card_pk)
    )
    return result.scalar_one_or_none() is not None


# ============================================================================
# OPÉRATIONS UTILISATEUR
# ============================================================================

async def create_user(
    db: AsyncSession,
    user_data: schemas.UserRegister
) -> models.User:
    """Crée un nouvel utilisateur avec authentification standard."""
    # Vérifier que l'email n'existe pas déjà
    result = await db.execute(
        select(models.User).where(models.User.email == user_data.email)
    )
    if result.scalars().first():
        raise ValueError("Email already registered")
    
    # Générer un username unique à partir de l'email
    username = user_data.email.split('@')[0]
    counter = 1
    original_username = username
    while True:
        result = await db.execute(
            select(models.User).where(models.User.username == username)
        )
        if not result.scalars().first():
            break
        username = f"{original_username}{counter}"
        counter += 1
    
    # Séparer full_name en first_name et last_name
    name_parts = user_data.full_name.split(' ', 1)
    first_name = name_parts[0] if name_parts else ""
    last_name = name_parts[1] if len(name_parts) > 1 else ""
    
    # Créer l'utilisateur
    db_user = models.User(
        email=user_data.email,
        username=username,
        hashed_password=hash_password(user_data.password),
        first_name=first_name,
        last_name=last_name,
        is_active=True,
        role="etudiant",
        is_verified=False,
    )
    
    db.add(db_user)
    await db.commit()
    await db.refresh(db_user)
    return db_user


async def get_user_by_email(
    db: AsyncSession,
    email: str
) -> models.User | None:
    """Récupère un utilisateur par son email."""
    result = await db.execute(
        select(models.User).where(models.User.email == email)
    )
    return result.scalars().first()


async def get_user_by_username(
    db: AsyncSession,
    username: str
) -> models.User | None:
    """Récupère un utilisateur par son username."""
    result = await db.execute(
        select(models.User).where(models.User.username == username)
    )
    return result.scalars().first()


async def get_user_by_id(
    db: AsyncSession,
    user_pk: int
) -> models.User | None:
    """Récupère un utilisateur par son ID."""
    result = await db.execute(
        select(models.User).where(models.User.user_pk == user_pk)
    )
    return result.scalars().first()


async def get_user_by_google_id(
    db: AsyncSession,
    google_id: str
) -> models.User | None:
    """Récupère un utilisateur par son Google ID."""
    result = await db.execute(
        select(models.User).where(models.User.google_id == google_id)
    )
    return result.scalars().first()


async def authenticate_user(
    db: AsyncSession,
    email: str,
    password: str
) -> models.User | None:
    """Authentifie un utilisateur avec email et mot de passe."""
    user = await get_user_by_email(db, email)
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


async def update_user(
    db: AsyncSession,
    user: models.User,
    user_data: schemas.UserUpdate
) -> models.User:
    """Met à jour les informations d'un utilisateur."""
    if user_data.first_name is not None:
        user.first_name = user_data.first_name
    if user_data.last_name is not None:
        user.last_name = user_data.last_name
    if user_data.bio is not None:
        user.bio = user_data.bio
    if user_data.profile_picture is not None:
        user.profile_picture = user_data.profile_picture
    
    user.updated_at = datetime.utcnow()
    
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def update_last_login(
    db: AsyncSession,
    user: models.User
) -> models.User:
    """Met à jour la date de dernière connexion."""
    user.last_login = datetime.utcnow()
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def deactivate_user(
    db: AsyncSession,
    user: models.User
) -> models.User:
    """Désactive un compte utilisateur."""
    user.is_active = False
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


# ============================================================================
# OPÉRATIONS SCORES
# ============================================================================

from .core.anki import anki_review

async def create_score(
    db: AsyncSession,
    user_pk: int,
    score_data: schemas.UserScoreCreate
) -> models.UserScore:
    """Crée un nouvel enregistrement de score et met à jour l'algorithme Anki."""
    # 1. Créer le score
    db_score = models.UserScore(
        user_pk=user_pk,
        deck_pk=score_data.deck_pk,
        card_pk=score_data.card_pk,
        score=score_data.score,
        is_correct=score_data.is_correct,
        time_spent=score_data.time_spent,
        quiz_type=score_data.quiz_type  # Ajout du champ manquant
    )
    
    db.add(db_score)
    
    # 2. Mettre à jour les statistiques de l'utilisateur
    user = await get_user_by_id(db, user_pk)
    if user:
        user.total_score += score_data.score
        if score_data.is_correct:
            user.total_cards_learned += 1
        user.total_cards_reviewed += 1
        db.add(user)
        
    # 3. Algorithme Anki : état de révision propre à l'utilisateur
    if score_data.card_pk:
        result = await db.execute(select(models.Card).where(models.Card.card_pk == score_data.card_pk))
        card = result.scalar_one_or_none()

        if card:
            if score_data.score < 50:
                grade = 0  # Again
            elif score_data.score < 75:
                grade = 1  # Hard
            elif score_data.score < 90:
                grade = 2  # Good
            else:
                grade = 3  # Easy

            # CardPerformance est le stockage individuel. Une carte sans deck explicite
            # ne peut pas être associée à une performance deck valide.
            if score_data.deck_pk:
                perf_result = await db.execute(
                    select(models.CardPerformance).where(
                        (models.CardPerformance.user_pk == user_pk) &
                        (models.CardPerformance.card_pk == score_data.card_pk)
                    )
                )
                performance = perf_result.scalar_one_or_none()
                if performance is None:
                    performance = models.CardPerformance(
                        user_pk=user_pk,
                        card_pk=score_data.card_pk,
                        deck_pk=score_data.deck_pk,
                        correct_count=0,
                        incorrect_count=0,
                        total_attempts=0,
                        priority_score=0.0,
                        easiness=2.5,
                        interval=0,
                        consecutive_correct=0,
                        next_review=datetime.utcnow(),
                        box=0,
                    )
                    db.add(performance)
                    await db.flush()

                performance.total_attempts += 1
                if score_data.is_correct:
                    performance.correct_count += 1
                else:
                    performance.incorrect_count += 1
                performance.priority_score = (
                    performance.incorrect_count * 2
                ) - performance.correct_count
                performance.last_reviewed_at = datetime.utcnow()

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
                db.add(performance)

            # Mettre à jour les stats du UserDeck si possible
            if score_data.deck_pk:
                ud_result = await db.execute(
                    select(models.UserDeck).where(
                        (models.UserDeck.user_pk == user_pk) & 
                        (models.UserDeck.deck_pk == score_data.deck_pk)
                    )
                )
                user_deck = ud_result.scalar_one_or_none()
                
                # Si le UserDeck n'existe pas, le créer (cas du premier quiz)
                if not user_deck:
                    user_deck = models.UserDeck(
                        user_pk=user_pk,
                        deck_pk=score_data.deck_pk,
                    )
                    db.add(user_deck)
                    # Flush pour que SQLAlchemy initialise les valeurs par défaut
                    await db.flush()
                    # Rafraîchir l'objet pour obtenir les valeurs par défaut de la DB
                    await db.refresh(user_deck)
                
                # Mise à jour des statistiques du UserDeck
                user_deck.total_attempts += 1
                user_deck.total_points += score_data.score
                if score_data.is_correct:
                    user_deck.successful_attempts += 1
                
                # Stats par type
                if score_data.quiz_type == "frappe":
                    user_deck.points_frappe += score_data.score
                elif score_data.quiz_type == "association":
                    user_deck.points_association += score_data.score
                elif score_data.quiz_type == "qcm":
                    user_deck.points_qcm += score_data.score
                elif score_data.quiz_type == "classique":
                    user_deck.points_classique += score_data.score
                    
                # Mise à jour des compteurs de cartes maîtrisées/en cours/à revoir
                await update_user_deck_anki_stats(db, user_deck)
                
                # Mise à jour des statistiques globales du Deck (total_correct, total_attempts)
                deck_result = await db.execute(select(models.Deck).where(models.Deck.deck_pk == score_data.deck_pk))
                deck = deck_result.scalar_one_or_none()
                if deck:
                    deck.total_attempts += 1
                    if score_data.is_correct:
                        deck.total_correct += 1
                    db.add(deck)
    
    await db.commit()
    await db.refresh(db_score)
    return db_score


async def get_user_scores(
    db: AsyncSession,
    user_pk: int,
    limit: int = 100,
    offset: int = 0
) -> list[models.UserScore]:
    """Récupère les scores d'un utilisateur."""
    result = await db.execute(
        select(models.UserScore)
        .where(models.UserScore.user_pk == user_pk)
        .order_by(models.UserScore.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all()


async def get_user_deck_scores(
    db: AsyncSession,
    user_pk: int,
    deck_pk: int,
    limit: int = 100,
    offset: int = 0
) -> list[models.UserScore]:
    """Récupère les scores d'un utilisateur pour un deck spécifique."""
    result = await db.execute(
        select(models.UserScore)
        .where(
            (models.UserScore.user_pk == user_pk) &
            (models.UserScore.deck_pk == deck_pk)
        )
        .order_by(models.UserScore.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all()


# ============================================================================
# OPÉRATIONS AUDIO
# ============================================================================

async def create_user_audio(
    db: AsyncSession,
    user_pk: int,
    audio_data: schemas.UserAudioCreate
) -> models.UserAudio:
    """Crée un nouvel enregistrement audio utilisateur."""
    db_audio = models.UserAudio(
        user_pk=user_pk,
        card_pk=audio_data.card_pk,
        filename=audio_data.filename,
        audio_url=audio_data.audio_url,
        duration=audio_data.duration,
        quality_score=audio_data.quality_score,
        notes=audio_data.notes,
    )
    
    db.add(db_audio)
    await db.commit()
    await db.refresh(db_audio)
    return db_audio


async def get_user_audio(
    db: AsyncSession,
    user_pk: int,
    limit: int = 50,
    offset: int = 0
) -> list[models.UserAudio]:
    """Récupère les enregistrements audio d'un utilisateur."""
    result = await db.execute(
        select(models.UserAudio)
        .where(models.UserAudio.user_pk == user_pk)
        .order_by(models.UserAudio.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all()


async def delete_user_audio(
    db: AsyncSession,
    audio_pk: int,
    user_pk: int
) -> bool:
    """Supprime un enregistrement audio utilisateur."""
    result = await db.execute(
        select(models.UserAudio)
        .where(
            (models.UserAudio.audio_pk == audio_pk) &
            (models.UserAudio.user_pk == user_pk)
        )
    )
    audio = result.scalars().first()
    
    if not audio:
        return False
    
    await db.delete(audio)
    await db.commit()
    return True


# ============================================================================
# OPÉRATIONS DECKS UTILISATEUR
# ============================================================================

async def add_user_deck(
    db: AsyncSession,
    user_pk: int,
    deck_pk: int
) -> models.UserDeck:
    """Ajoute un deck à la collection d'un utilisateur."""
    # Vérifier que le deck n'est pas déjà dans la collection
    result = await db.execute(
        select(models.UserDeck).where(
            (models.UserDeck.user_pk == user_pk) &
            (models.UserDeck.deck_pk == deck_pk)
        )
    )
    if result.scalars().first():
        raise ValueError("Deck already in user collection")
    
    user_deck = models.UserDeck(
        user_pk=user_pk,
        deck_pk=deck_pk,
    )
    
    db.add(user_deck)
    await db.commit()
    await db.refresh(user_deck)
    
    # Charger la relation deck pour la réponse API
    # On utilise une nouvelle requête pour charger l'objet avec sa relation
    stmt = select(models.UserDeck).options(joinedload(models.UserDeck.deck)).where(models.UserDeck.user_deck_pk == user_deck.user_deck_pk)
    result = await db.execute(stmt)
    return result.unique().scalar_one()


async def update_user_deck_anki_stats(
    db: AsyncSession,
    user_deck: models.UserDeck,
    commit_changes: bool = False
) -> models.UserDeck:
    """Met à jour les compteurs de cartes maîtrisées/en cours/à revoir pour un UserDeck."""
    
    # 1. Compter le nombre total de cartes dans le deck (Shared)
    stmt_total = select(func.count(models.Card.card_pk)).where(models.Card.deck_pk == user_deck.deck_pk)
    result_total = await db.execute(stmt_total)
    total_cards = result_total.scalar() or 0
    
    # 2. Récupérer les performances de l'utilisateur pour ce deck
    stmt_perf = select(models.CardPerformance).where(
        (models.CardPerformance.user_pk == user_deck.user_pk) &
        (models.CardPerformance.deck_pk == user_deck.deck_pk)
    )
    result_perf = await db.execute(stmt_perf)
    performances = result_perf.scalars().all()
    
    # 3. Initialiser les compteurs
    mastered_cards = 0
    review_cards = 0
    
    # Set des cartes ayant une performance (pour déduire celles qui n'en ont pas)
    seen_cards_count = 0
    
    for perf in performances:
        if perf.total_attempts > 0:
            seen_cards_count += 1
            # Logique alignée avec schemas.py (Label)
            
            # Maîtrisée : Dernière réponse correcte (consecutive_correct provient d'un join normalement, 
            # mais ici on doit déduire ou charger.
            # ATTENTION : CardPerformance contient les stats, mais consecutive_correct est sur Card pour Anki.
            # MAIS Card est partagé. 
            # D'après les dernières modifications, on veut que le statut suive la performance perso.
            # On va utiliser une logique simplifiée basée sur CardPerformance car on ne veut pas join Card pour chaque perf dans une boucle.
            
            # Logique stricte :
            # Maîtrisée = correct_count > 0 ET dernière réponse PAS incorrecte?
            # Sans timestamp précis par réponse, difficile de savoir "dernière".
            # Cependant, schemas.py utilise consecutive_correct de la CARTE.
            # Si on veut aligner TOTALEMENT, on devrait join Cards.
            pass

    # Les états de révision sont maintenant stockés dans CardPerformance,
    # qui est propre à l'utilisateur. Ne jamais joindre les champs Anki globaux de Card.
    mastered_cards = 0
    review_cards = 0

    for perf in performances:
        if perf.total_attempts <= 0:
            continue
        if perf.consecutive_correct > 0:
            mastered_cards += 1
        else:
            review_cards += 1
            
    # Learning (En cours) = Total - (Mastered + Review)
    # Cela couvre :
    # 1. Les cartes sans enregistrement CardPerformance
    # 2. Les cartes avec CardPerformance mais attempts == 0
    learning_cards = max(0, total_cards - mastered_cards - review_cards)
            
    # 4. Mettre à jour le UserDeck
    user_deck.mastered_cards = mastered_cards
    user_deck.learning_cards = learning_cards
    user_deck.review_cards = review_cards
    
    db.add(user_deck)
    
    # Commit conditionnel
    if commit_changes:
        await db.commit()
        await db.refresh(user_deck)
    
    return user_deck


async def get_user_decks(
    db: AsyncSession,
    user_pk: int
) -> list[models.UserDeck]:
    """Récupère tous les decks de l'utilisateur avec les stats Anki à jour."""
    repaired = await crud_access.sync_active_deck_subscriptions(db, user_pk)
    if repaired:
        await db.commit()

    result = await db.execute(
        select(models.UserDeck)
        .options(joinedload(models.UserDeck.deck))
        .where(models.UserDeck.user_pk == user_pk)
        .order_by(models.UserDeck.added_at.desc())
    )
    user_decks = result.unique().scalars().all()
    
    # Mettre à jour les stats Anki pour chaque deck
    for user_deck in user_decks:
        await update_user_deck_anki_stats(db, user_deck)
        
    return user_decks


async def get_all_decks_with_user_stats(
    db: AsyncSession,
    user_pk: int
) -> list[models.UserDeck]:
    """
    Récupère TOUS les decks du système avec les stats personnalisées de l'utilisateur.
    Pour les decks que l'utilisateur n'a pas encore commencés, retourne des stats à 0.
    """
    # 1. Récupérer tous les decks du système
    all_decks_result = await db.execute(
        select(models.Deck).order_by(models.Deck.name)
    )
    all_decks = all_decks_result.scalars().all()
    
    # 2. Récupérer les user_decks existants pour cet utilisateur
    user_decks_result = await db.execute(
        select(models.UserDeck)
        .options(joinedload(models.UserDeck.deck))
        .where(models.UserDeck.user_pk == user_pk)
    )
    user_decks_dict = {
        ud.deck_pk: ud 
        for ud in user_decks_result.unique().scalars().all()
    }
    
    # 3. Créer une liste de UserDeck pour tous les decks
    result_list = []
    
    for deck in all_decks:
        if deck.deck_pk in user_decks_dict:
            # L'utilisateur a déjà commencé ce deck
            user_deck = user_decks_dict[deck.deck_pk]
            await update_user_deck_anki_stats(db, user_deck)
            result_list.append(user_deck)
        else:
            # L'utilisateur n'a pas encore commencé ce deck
            # Créer un objet UserDeck temporaire avec des stats à 0
            temp_user_deck = models.UserDeck(
                user_deck_pk=0,  # Temporaire, non sauvegardé en DB
                user_pk=user_pk,
                deck_pk=deck.deck_pk,
                deck=deck,
                added_at=datetime.utcnow(),
                last_studied=None,
                total_points=0,
                total_attempts=0,
                successful_attempts=0,
                points_frappe=0,
                points_association=0,
                points_qcm=0,
                points_classique=0,
                mastered_cards=0,
                learning_cards=0,
                review_cards=0
            )
            result_list.append(temp_user_deck)
    
    return result_list


async def get_user_deck_stats(
    db: AsyncSession,
    user_pk: int,
    deck_pk: int
) -> models.UserDeck:
    """
    Récupère les statistiques d'un deck spécifique pour l'utilisateur.
    Gère le cas où le deck n'a pas encore été commencé (retourne des stats à 0).
    """
    # 1. Vérifier si un UserDeck existe
    result = await db.execute(
        select(models.UserDeck)
        .options(joinedload(models.UserDeck.deck))
        .where(
            (models.UserDeck.user_pk == user_pk) & 
            (models.UserDeck.deck_pk == deck_pk)
        )
    )
    user_deck = result.unique().scalar_one_or_none()

    if user_deck:
        # Mettre à jour les stats Anki avant de retourner
        await update_user_deck_anki_stats(db, user_deck)
        return user_deck

    # 2. Si non, récupérer le deck de base
    deck_result = await db.execute(
        select(models.Deck).where(models.Deck.deck_pk == deck_pk)
    )
    deck = deck_result.scalar_one_or_none()

    if not deck:
        raise ValueError("Deck not found")

    # 3. Créer un objet UserDeck temporaire (stats à 0)
    return models.UserDeck(
        user_deck_pk=0,
        user_pk=user_pk,
        deck_pk=deck_pk,
        deck=deck,
        added_at=datetime.utcnow(),
        last_studied=None,
        total_points=0,
        total_attempts=0,
        successful_attempts=0,
        points_frappe=0,
        points_association=0,
        points_qcm=0,
        points_classique=0,
        mastered_cards=0,
        learning_cards=0,
        review_cards=0
    )


async def remove_user_deck(
    db: AsyncSession,
    user_pk: int,
    deck_pk: int
) -> bool:
    """
    Supprime un deck de la collection d'un utilisateur.
    
    Retourne True même si le deck n'existe pas dans la collection,
    car le résultat final est le même : le deck n'est pas dans la collection.
    Cela permet de "supprimer" des decks système que l'utilisateur n'a jamais commencés.
    """
    result = await db.execute(
        select(models.UserDeck).where(
            (models.UserDeck.user_pk == user_pk) &
            (models.UserDeck.deck_pk == deck_pk)
        )
    )
    user_deck = result.scalars().first()
    
    if user_deck:
        await db.delete(user_deck)
        await db.commit()
    
    # Retourne toujours True car le résultat final est atteint
    return True


# ============================================================================
# STATISTIQUES UTILISATEUR
# ============================================================================

async def get_user_stats(
    db: AsyncSession,
    user_pk: int
) -> schemas.UserStatsResponse:
    """Récupère les statistiques complètes d'un utilisateur."""
    user = await get_user_by_id(db, user_pk)
    
    if not user:
        raise ValueError("User not found")
    
    # Compter les enregistrements audio
    audio_result = await db.execute(
        select(models.UserAudio).where(models.UserAudio.user_pk == user_pk)
    )
    audio_count = len(audio_result.scalars().all())
    
    # Compter les decks
    decks_result = await db.execute(
        select(models.UserDeck).where(models.UserDeck.user_pk == user_pk)
    )
    decks_count = len(decks_result.scalars().all())
    
    # Compter les scores
    scores_result = await db.execute(
        select(models.UserScore).where(models.UserScore.user_pk == user_pk)
    )
    scores = scores_result.scalars().all()
    
    # Calculer la moyenne des scores
    average_score = 0
    if scores:
        average_score = sum(s.score for s in scores) / len(scores)
    
    return schemas.UserStatsResponse(
        total_score=user.total_score,
        total_cards_learned=user.total_cards_learned,
        total_cards_reviewed=user.total_cards_reviewed,
        total_decks=decks_count,
        total_audio_records=audio_count,
        last_login=user.last_login,
    )
