from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import get_password_hash
from app.models.ai import ScopeCheck, TranscriptChunk, VideoChapter, VideoSummary
from app.models.engineering import (
    Challenge,
    EngineeringRoom,
    Mission,
    PersonalMemory,
    Project,
    RoomMessage,
    SkillEvidence,
)
from app.models.user import User
from app.models.video import Channel, Video


async def seed_initial_data(db: AsyncSession) -> None:
    """Pre-populate TechRoom in development/test environments only. Never seeds in production."""
    if settings.ENVIRONMENT == "production":
        return
    # 1. Seed or get creators
    users_data = [
        {"email": "alex@bytebyte.dev", "username": "alex_xu", "role": "creator"},
        {"email": "kelsey@cloudnative.io", "username": "kelsey_hightower", "role": "creator"},
        {"email": "tiangolo@fastapi.tiangolo.com", "username": "tiangolo", "role": "creator"},
        {"email": "dan@react.dev", "username": "dan_abramov", "role": "creator"},
    ]
    
    user_map = {}
    for ud in users_data:
        existing_u = (await db.execute(select(User).where(User.username == ud["username"]))).scalar_one_or_none()
        if not existing_u:
            u = User(
                email=ud["email"],
                username=ud["username"],
                hashed_password=get_password_hash("DevPassword123!"),
                role=ud["role"],
            )
            db.add(u)
            await db.flush()
            user_map[ud["username"]] = u
        else:
            user_map[ud["username"]] = existing_u

    # 2. Seed or get channels
    channels_data = [
        {
            "owner_username": "alex_xu",
            "handle": "systemdesign",
            "title": "System Design Decoded",
            "description": "Enterprise software architecture, scale, and distributed consensus.",
            "avatar_url": "https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=150&auto=format&fit=crop&q=80",
            "subscribers_count": 128000,
        },
        {
            "owner_username": "kelsey_hightower",
            "handle": "devops_pro",
            "title": "Cloud Native & DevOps",
            "description": "Containers, Kubernetes, Observability, and Linux internals.",
            "avatar_url": "https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?w=150&auto=format&fit=crop&q=80",
            "subscribers_count": 94000,
        },
        {
            "owner_username": "tiangolo",
            "handle": "backend_mastery",
            "title": "Modern Backend Engineering",
            "description": "Async Python, High performance APIs, PostgreSQL, and Celery.",
            "avatar_url": "https://images.unsplash.com/photo-1500648767791-00dcc994a43e?w=150&auto=format&fit=crop&q=80",
            "subscribers_count": 142000,
        },
        {
            "owner_username": "dan_abramov",
            "handle": "react_architecture",
            "title": "React Architecture & Systems",
            "description": "Deep dive into React 19, server actions, concurrent rendering, and performance optimization.",
            "avatar_url": "https://images.unsplash.com/photo-1535713875002-d1d0cf377fde?w=150&auto=format&fit=crop&q=80",
            "subscribers_count": 165000,
        },
    ]

    channel_map = {}
    for cd in channels_data:
        existing_c = (await db.execute(select(Channel).where(Channel.handle == cd["handle"]))).scalar_one_or_none()
        if not existing_c:
            owner = user_map[cd["owner_username"]]
            c = Channel(
                owner_id=owner.id,
                handle=cd["handle"],
                title=cd["title"],
                description=cd["description"],
                avatar_url=cd["avatar_url"],
                subscribers_count=cd["subscribers_count"],
            )
            db.add(c)
            await db.flush()
            channel_map[cd["handle"]] = c
        else:
            channel_map[cd["handle"]] = existing_c

    # 3. Seed videos across all Explore Topics
    videos_data = [
        # System Design
        {
            "channel_handle": "systemdesign",
            "title": "Building Resilient Task Queues with Redis, Celery & PostgreSQL Outbox",
            "description": "Eliminating race conditions and message drops using transactional outbox pattern with SQLAlchemy 2.0 and Celery.",
            "category": "System Design",
            "tags": "redis,celery,outbox,postgres,architecture",
            "duration_seconds": 420,
            "views_count": 28410,
            "thumbnail_url": "https://images.unsplash.com/photo-1558494949-ef010cbdcc31?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_01",
        },
        {
            "channel_handle": "systemdesign",
            "title": "Designing a Distributed Rate Limiter: Token Bucket vs Leaky Bucket",
            "description": "Detailed walkthrough of sliding window counters, Redis sorted sets, and DDoS mitigation strategies.",
            "category": "System Design",
            "tags": "ratelimit,redis,systemdesign,algorithms",
            "duration_seconds": 630,
            "views_count": 41200,
            "thumbnail_url": "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_02",
        },
        {
            "channel_handle": "systemdesign",
            "title": "Mastering Distributed Transactions: 2PC vs Saga Pattern in Microservices",
            "description": "How to coordinate transactions across distributed services without distributed locking or data corruption.",
            "category": "System Design",
            "tags": "systemdesign,distributed,saga,microservices,kafka",
            "duration_seconds": 890,
            "views_count": 74200,
            "thumbnail_url": "https://images.unsplash.com/photo-1451187580459-43490279c0fa?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_sd3",
        },

        # DevOps
        {
            "channel_handle": "devops_pro",
            "title": "Zero-Downtime Deployments with Docker, Traefik & GitHub Actions",
            "description": "Blue-green and canary deployment patterns with zero packet drops in production CI/CD pipelines.",
            "category": "DevOps",
            "tags": "docker,cicd,traefik,devops",
            "duration_seconds": 840,
            "views_count": 19540,
            "thumbnail_url": "https://images.unsplash.com/photo-1607799279861-4dd421887fb3?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_03",
        },
        {
            "channel_handle": "devops_pro",
            "title": "Kubernetes Production Post-Mortem: Debugging OOMKilled, Evictions & Pod Networking",
            "description": "Root cause analysis of real production cluster crashes, cgroup memory limits, and CoreDNS bottlenecks.",
            "category": "DevOps",
            "tags": "kubernetes,docker,devops,networking,linux",
            "duration_seconds": 820,
            "views_count": 38900,
            "thumbnail_url": "https://images.unsplash.com/photo-1544197150-b99a580bb7a8?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_k8s",
        },

        # Database
        {
            "channel_handle": "backend_mastery",
            "title": "PostgreSQL Indexing & EXPLAIN ANALYZE Performance Tuning",
            "description": "How to debug slow queries, choose between B-Tree, GIN, and BRIN indexes, and optimize joins.",
            "category": "Database",
            "tags": "postgres,sql,indexing,performance",
            "duration_seconds": 780,
            "views_count": 35890,
            "thumbnail_url": "https://images.unsplash.com/photo-1544383835-bda2bc66a55d?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_04",
        },
        {
            "channel_handle": "backend_mastery",
            "title": "Designing Write-Heavy Distributed Databases with ClickHouse & PostgreSQL Partitioning",
            "description": "Ingesting 100K events per second: columnar storage mechanics, vector execution, and zero lock contention.",
            "category": "Database",
            "tags": "database,postgres,clickhouse,sharding,analytics",
            "duration_seconds": 710,
            "views_count": 44100,
            "thumbnail_url": "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_db2",
        },

        # Python
        {
            "channel_handle": "backend_mastery",
            "title": "FastAPI + SQLAlchemy 2.0 Async Modular Monolith Architecture",
            "description": "Clean domain boundaries, dependency injection, async session management, and Alembic migrations.",
            "category": "Python",
            "tags": "fastapi,python,sqlalchemy,async",
            "duration_seconds": 960,
            "views_count": 52100,
            "thumbnail_url": "https://images.unsplash.com/photo-1515879218367-8466d910aaa4?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_05",
        },
        {
            "channel_handle": "backend_mastery",
            "title": "High-Performance Asyncio: Concurrency, Event Loops & Connection Pooling",
            "description": "Under the hood of Python async runtime:uvloop, avoiding blocking calls, and socket pooling at scale.",
            "category": "Python",
            "tags": "python,asyncio,concurrency,performance",
            "duration_seconds": 640,
            "views_count": 31400,
            "thumbnail_url": "https://images.unsplash.com/photo-1526379095098-d400fd0bf935?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_py2",
        },

        # Rust
        {
            "channel_handle": "systemdesign",
            "title": "Rust for Python Engineers: Concurrency, Ownership & High Throughput",
            "description": "Why and how Python teams extend backend performance bottlenecks with Rust pyo3 bindings.",
            "category": "Rust",
            "tags": "rust,python,concurrency,memory",
            "duration_seconds": 690,
            "views_count": 17400,
            "thumbnail_url": "https://images.unsplash.com/photo-1555066931-4365d14bab8c?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_06",
        },
        {
            "channel_handle": "systemdesign",
            "title": "Zero-Cost Abstractions: Writing a High-Performance Redis Clone in Rust",
            "description": "Building an in-memory key-value cache from scratch using Tokio async networking and zero-copy byte parsing.",
            "category": "Rust",
            "tags": "rust,redis,networking,tokio,concurrency",
            "duration_seconds": 920,
            "views_count": 61500,
            "thumbnail_url": "https://images.unsplash.com/photo-1518770660439-4636190af475?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_rust2",
        },

        # React
        {
            "channel_handle": "react_architecture",
            "title": "React 19 Server Components, Actions & Full-Stack Next.js Architecture",
            "description": "Deep dive into RSC streaming boundaries, optimistic updates, Server Actions, and bundle minimization.",
            "category": "React",
            "tags": "react,react19,nextjs,typescript,frontend",
            "duration_seconds": 750,
            "views_count": 68400,
            "thumbnail_url": "https://images.unsplash.com/photo-1633356122544-f134324a6cee?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_react1",
        },
        {
            "channel_handle": "react_architecture",
            "title": "Building High-Throughput Micro-Frontends with React, Vite & TypeScript",
            "description": "Module Federation, runtime contract validation, and isolated state bridges across enterprise frontends.",
            "category": "React",
            "tags": "react,state,performance,microfrontends,typescript",
            "duration_seconds": 610,
            "views_count": 32100,
            "thumbnail_url": "https://images.unsplash.com/photo-1581291518857-4e27b48ff24e?w=800&auto=format&fit=crop&q=80",
            "status": "ready",
            "provider_video_id": "seed_stream_react2",
        },
    ]

    for vd in videos_data:
        existing_v = (await db.execute(select(Video).where(Video.title == vd["title"]))).scalar_one_or_none()
        if existing_v:
            continue

        channel = channel_map[vd["channel_handle"]]
        v = Video(
            channel_id=channel.id,
            title=vd["title"],
            description=vd["description"],
            category=vd["category"],
            tags=vd["tags"],
            duration_seconds=vd["duration_seconds"],
            views_count=vd["views_count"],
            thumbnail_url=vd["thumbnail_url"],
            status=vd["status"],
            provider_video_id=vd["provider_video_id"],
        )
        db.add(v)
        await db.flush()

        # Seed Scope Guard approval
        db.add(ScopeCheck(
            video_id=v.id,
            score=0.99,
            decision="approved",
            reason=f"Verified developer technical tutorial passing developer-only policy for {vd['category']}.",
        ))

        # Seed Summary & Chapters
        db.add(VideoSummary(
            video_id=v.id,
            tldr=f"In-depth technical breakdown of {v.title}.",
            key_takeaways=[
                "Guaranteed reliable execution and resilience patterns.",
                "Production-tested architectural best practices.",
                "Hands-on code snippets with timestamped citations.",
            ],
            code_concepts=[v.category, "Clean Architecture", "Production Ready"],
        ))

        db.add(VideoChapter(
            video_id=v.id,
            start_time=0.0,
            end_time=float(v.duration_seconds // 3),
            title="1. Architecture & Foundations",
            summary="Understanding core trade-offs and edge cases.",
        ))
        db.add(VideoChapter(
            video_id=v.id,
            start_time=float(v.duration_seconds // 3),
            end_time=float((v.duration_seconds * 2) // 3),
            title="2. Implementation & Code Walkthrough",
            summary="Step-by-step code constructs and error handling.",
        ))
        db.add(VideoChapter(
            video_id=v.id,
            start_time=float((v.duration_seconds * 2) // 3),
            end_time=float(v.duration_seconds),
            title="3. Testing, Verification & Benchmarks",
            summary="Profiling performance, testing failures, and release gates.",
        ))

        # Seed Transcript chunks
        db.add(TranscriptChunk(
            video_id=v.id,
            start_time=0.0,
            end_time=float(v.duration_seconds // 3),
            text=f"Welcome to TechRoom. In this session we tackle {v.title}.",
        ))
        db.add(TranscriptChunk(
            video_id=v.id,
            start_time=float(v.duration_seconds // 3),
            end_time=float((v.duration_seconds * 2) // 3),
            text="Notice how the transactional boundaries isolate failures and avoid corrupting state.",
        ))

    # 4. Seed Engineering Missions
    has_mission = (await db.execute(select(Mission))).scalars().first()
    if not has_mission:
        m1 = Mission(
            title="Distributed Raft Consensus Engine",
            domain="System Design",
            difficulty="Advanced",
            description="Build a distributed replicated state machine implementing Raft consensus: leader election, log compaction, RPC heartbeats, and network partition recovery.",
            estimated_hours=14,
            stages=[
                {
                    "name": "Milestone 1: Heartbeats & Randomized Election Timers",
                    "tasks": [
                        {"id": "t1", "title": "Randomized Election Timer (150ms-300ms jitter)", "completed": True},
                        {"id": "t2", "title": "Candidate RequestVote RPC with Term Invariant", "completed": True},
                        {"id": "t3", "title": "Leader Heartbeat Broadcast & Follower Reset", "completed": True},
                    ]
                },
                {
                    "name": "Milestone 2: AppendEntries RPC & Log Matching Invariant",
                    "tasks": [
                        {"id": "t4", "title": "WAL Disk Persistence with O_DIRECT / fsync", "completed": True},
                        {"id": "t5", "title": "Log Index Conflict Truncation", "completed": True},
                        {"id": "t6", "title": "Leader Commit Index Advancement via Quorum", "completed": False},
                    ]
                },
                {
                    "name": "Milestone 3: Quorum Commit & State Machine Safety",
                    "tasks": [
                        {"id": "t7", "title": "Atomic Apply to In-Memory Key-Value State Machine", "completed": False},
                        {"id": "t8", "title": "Linearizable Read Lease Implementation", "completed": False},
                    ]
                }
            ],
        )
        m2 = Mission(
            title="Log-Structured Merge (LSM) Storage Engine",
            domain="Database",
            difficulty="Advanced",
            description="Design an embedded key-value storage engine modeled after RocksDB and BadgerDB with MemTable skiplist, SSTables, and Bloom filters.",
            estimated_hours=18,
            stages=[
                {
                    "name": "Milestone 1: MemTable Skiplist & Concurrent Write Buffer",
                    "tasks": [
                        {"id": "t9", "title": "Lock-Free Concurrent Skiplist Implementation", "completed": True},
                        {"id": "t10", "title": "WAL Replay and Crash Recovery", "completed": True},
                    ]
                },
                {
                    "name": "Milestone 2: SSTable Immutable Flush & Binary Block Encoding",
                    "tasks": [
                        {"id": "t11", "title": "Two-Pass Block Compression (Snappy/Zstd)", "completed": False},
                        {"id": "t12", "title": "Binary Block Index & Sparse Key Pointers", "completed": False},
                    ]
                },
            ],
        )
        m3 = Mission(
            title="Zero-Downtime Blue/Green Kubernetes Operator",
            domain="DevOps",
            difficulty="Intermediate",
            description="Build a production Kubernetes custom controller that reconciles CanaryDeployments, automates traffic shifting with Traefik/Ingress, and executes automatic rollback on 5xx error spikes.",
            estimated_hours=8,
            stages=[
                {
                    "name": "Milestone 1: CRD & Controller Scaffolding",
                    "tasks": [
                        {"id": "t13", "title": "Define Custom Resource Definition (CanaryDeployment)", "completed": True},
                        {"id": "t14", "title": "Reconciliation Loop for Pod Readiness and Health Probes", "completed": False},
                    ],
                },
                {
                    "name": "Milestone 2: Traefik Ingress Traffic Splitting",
                    "tasks": [
                        {"id": "t15", "title": "Dynamic Weight Ingress Traffic Splitting (90/10 Canary)", "completed": False},
                        {"id": "t16", "title": "Automated Metric-Driven Rollback on Error Spikes", "completed": False},
                    ],
                },
            ],
        )
        db.add_all([m1, m2, m3])

    # 5. Seed Engineering Challenges (Break My Code)
    has_challenge = (await db.execute(select(Challenge))).scalars().first()
    if not has_challenge:
        c1 = Challenge(
            title="Sliding Window Rate Limiter Over-Counting Bug",
            category="Algorithms",
            difficulty="Medium",
            language="python",
            description="Fix the rate limiter logic so that timestamps outside the rolling time window are properly evicted before checking capacity.",
            broken_code=(
                "def is_rate_limited(timestamps: list[int], window_sec: int, max_reqs: int, current_ts: int) -> bool:\n"
                "    # BUG: Fails to filter out expired requests outside current window\n"
                "    return len(timestamps) >= max_reqs\n"
            ),
            test_cases=[
                {"test": "is_rate_limited([10, 20, 30], 10, 2, 35) == False", "description": "Prunes expired requests outside 10s window"},
                {"test": "is_rate_limited([31, 32, 33], 10, 2, 35) == True", "description": "Detects capacity exceeded in window"},
                {"test": "is_rate_limited([], 10, 1, 35) == False", "description": "Allows first request on empty buffer"},
            ],
            solution_code=(
                "def is_rate_limited(timestamps: list[int], window_sec: int, max_reqs: int, current_ts: int) -> bool:\n"
                "    active = [t for t in timestamps if t >= (current_ts - window_sec)]\n"
                "    return len(active) >= max_reqs\n"
            ),
        )
        c2 = Challenge(
            title="Asyncio Task Cancellation Resource Leak",
            category="Concurrency",
            difficulty="Hard",
            language="python",
            description="Ensure that cancelled asyncio tasks correctly release database connection locks and do not leave hanging zombie sockets in the connection pool.",
            broken_code=(
                "import asyncio\n\n"
                "async def acquire_and_execute(lock: asyncio.Lock, query: str) -> str:\n"
                "    await lock.acquire()\n"
                "    await asyncio.sleep(0.1)\n"
                "    lock.release()\n"
                "    return 'executed'\n"
            ),
            test_cases=[
                {"test": "'async with' in solution_code or 'finally:' in solution_code", "description": "Guarantees lock release in finally or async context manager"},
            ],
            solution_code=(
                "import asyncio\n\n"
                "async def acquire_and_execute(lock: asyncio.Lock, query: str) -> str:\n"
                "    async with lock:\n"
                "        await asyncio.sleep(0.1)\n"
                "        return 'executed'\n"
            ),
        )
        db.add_all([c1, c2])

    # 6. Seed Projects & Live Collaborative Rooms
    has_room = (await db.execute(select(EngineeringRoom))).scalars().first()
    if not has_room:
        first_user = (await db.execute(select(User))).scalars().first()
        uid = first_user.id if first_user else "default_dev_user"
        r1 = EngineeringRoom(
            host_id=uid,
            title="Raft Log Compaction & Snapshotting Working Group",
            topic="Distributed Systems",
            is_live=True,
            shared_code="# Live Collaborative Workspace — Raft Log Compaction\n\ndef install_snapshot(term: int, snapshot_data: bytes):\n    # Synchronize state machine directly from snapshot\n    pass\n",
            shared_notes="## Working Group Notes\n- Compacting logs before index 1000\n- Preserving last_included_term in metadata header\n",
        )
        r2 = EngineeringRoom(
            host_id=uid,
            title="FastAPI Async Connection Pooling Benchmark & Debug",
            topic="Python Architecture",
            is_live=True,
            shared_code="# Async Connection Pool Benchmark\nimport asyncio\n\nasync def test_pool():\n    pass\n",
            shared_notes="## Benchmark Targets\n- 500 concurrent connections\n- Keep pool size at 20, overflow at 10\n",
        )
        db.add_all([r1, r2])
        await db.flush()

        msg = RoomMessage(room_id=r1.id, user_name="alex_xu", message="Welcome to the working group. Inspect line 4 for state machine snapshotting.")
        db.add(msg)

        p1 = Project(
            user_id=uid,
            name="TechRoom High-Throughput Core Architecture",
            repo_url="https://github.com/Tanish-o9/TechRoom",
            description="Production microservice topology with Envoy edge gateway, FastAPI async worker pool, and Redis cluster.",
            tech_stack=["FastAPI", "PostgreSQL", "Redis", "Celery", "React", "TypeScript"],
            architecture_map={"layers": ["ingress", "service", "cache", "database", "worker"]},
        )
        p2 = Project(
            user_id=uid,
            name="nexus-edge-gateway",
            repo_url="https://github.com/Tanish-o9/nexus-edge-gateway",
            description="High-throughput reverse proxy with eBPF metrics and distributed token bucket rate limiting.",
            tech_stack=["Rust", "Tokio", "eBPF", "Redis"],
            architecture_map={"layers": ["proxy_core", "rate_limiter", "metrics_ebpf"]},
        )
        p3 = Project(
            user_id=uid,
            name="stream-analytics-olap",
            repo_url="https://github.com/Tanish-o9/stream-analytics-olap",
            description="Event streaming ingestion pipeline targeting ClickHouse with sub-second aggregate views.",
            tech_stack=["Python", "ClickHouse", "FastAPI", "Kafka"],
            architecture_map={"layers": ["kafka_consumer", "batch_writer", "clickhouse_engine"]},
        )
        db.add_all([p1, p2, p3])

        # 7. Seed Skill Evidence
        ev1 = SkillEvidence(
            user_id=uid,
            skill_name="Distributed Systems & Consensus",
            level="Expert",
            score=96,
            evidence_type="Mission: Distributed Raft Consensus Engine (Quorum Proof)",
        )
        ev2 = SkillEvidence(
            user_id=uid,
            skill_name="High-Throughput PostgreSQL Indexing",
            level="Advanced",
            score=92,
            evidence_type="Challenge: EXPLAIN ANALYZE B-Tree/GIN Tuning",
        )
        ev3 = SkillEvidence(
            user_id=uid,
            skill_name="Async Microservices Architecture",
            level="Advanced",
            score=89,
            evidence_type="Challenge: Celery Transactional Outbox Pattern",
        )
        ev4 = SkillEvidence(
            user_id="default_dev_user",
            skill_name="Distributed Systems & Consensus",
            level="Expert",
            score=96,
            evidence_type="Mission: Distributed Raft Consensus Engine (Quorum Proof)",
        )
        ev5 = SkillEvidence(
            user_id="default_dev_user",
            skill_name="High-Throughput PostgreSQL Indexing",
            level="Advanced",
            score=92,
            evidence_type="Challenge: EXPLAIN ANALYZE B-Tree/GIN Tuning",
        )
        ev6 = SkillEvidence(
            user_id="default_dev_user",
            skill_name="React 19 Architecture & Server Components",
            level="Advanced",
            score=94,
            evidence_type="Session: High-Throughput Micro-Frontends",
        )
        db.add_all([ev1, ev2, ev3, ev4, ev5, ev6])
        mem1 = PersonalMemory(
            user_id=uid,
            title="Raft Log Compaction Invariants",
            category="Decision",
            content="Always retain last_included_index and last_included_term in metadata header to allow stale followers to catch up.",
            tags=["consensus", "raft", "storage"],
        )
        db.add_all([ev1, ev2, ev3, mem1])

    await db.commit()
