#include <cstdint>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <new>
#include <algorithm>

// All mutable core and Lua allocations live at stable addresses for one duel.
// The free lists are part of the captured image. Outside a duel the CRT owns
// allocations (notably static initialization before this DLL is first used).
namespace {
constexpr size_t capacity = 128u << 20;
struct alignas(16) Block { size_t bucket, next; };
struct alignas(16) State { size_t used, free[24]; };
alignas(4096) static unsigned char storage[capacity];
bool active = false;
State& state() { return *reinterpret_cast<State*>(storage); }
bool inside(void* p) {
    auto n=reinterpret_cast<uintptr_t>(p), base=reinterpret_cast<uintptr_t>(storage);
    return n>=base && n<base+capacity;
}
void* allocate(size_t n) {
    if(!active) return std::malloc(n?n:1);
    size_t k=0,bytes=16;
    while(bytes<n && k<23) {++k; bytes*=2;}
    auto& s=state();
    if(bytes<n) return nullptr;
    size_t pos=s.free[k];
    if(pos) s.free[k]=reinterpret_cast<Block*>(storage+pos)->next;
    else {
        if(bytes+sizeof(Block)>capacity-s.used) return nullptr;
        pos=s.used; s.used+=bytes+sizeof(Block);
    }
    auto* block=reinterpret_cast<Block*>(storage+pos);
    block->bucket=k;
    return block+1;
}
void release(void* ptr) noexcept {
    if(!ptr) return;
    if(!inside(ptr)) {std::free(ptr);return;}
    auto* block=static_cast<Block*>(ptr)-1;
    auto& head=state().free[block->bucket];
    block->next=head;head=reinterpret_cast<unsigned char*>(block)-storage;
}
}
void* operator new(size_t n) {if(auto* p=allocate(n))return p;throw std::bad_alloc();}
void* operator new[](size_t n) { return ::operator new(n); }
void operator delete(void* p) noexcept {release(p);}
void operator delete[](void* p) noexcept {release(p);}
void operator delete(void* p,size_t) noexcept {release(p);}
void operator delete[](void* p,size_t) noexcept {release(p);}
extern "C" void* practice_resize(void* ptr,size_t n) {
    if(!n){release(ptr);return nullptr;}
    if(!ptr)return allocate(n);
    if(!inside(ptr))return std::realloc(ptr,n);
    auto old=size_t(16)<<(static_cast<Block*>(ptr)-1)->bucket;
    if(n<=old)return ptr;
    auto* p=allocate(n);
    if(p){std::memcpy(p,ptr,old);release(ptr);}
    return p;
}
extern "C" __declspec(dllexport) void arena_begin() {state()={};state().used=sizeof(State);active=true;}
extern "C" __declspec(dllexport) void arena_end() {active=false;}
extern "C" __declspec(dllexport) size_t arena_used() {return state().used;}
extern "C" __declspec(dllexport) void* arena_address() {return storage;}
