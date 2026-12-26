/* A flush or type change may race a sample on a different COM thread.
 * Keep the lock per transform. Critical sections allow status queries from
 * inside ProcessMessage, and MinGW cleanup covers every early return. */
static inline void unlock_stream(CRITICAL_SECTION **lock)
{
    LeaveCriticalSection(*lock);
}

#define LOCK_STREAM(object) \
    CRITICAL_SECTION *guard __attribute__((cleanup(unlock_stream))) = &(object)->lock; \
    EnterCriticalSection(guard)
