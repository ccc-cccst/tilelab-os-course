#include "fs.h"
#include <algorithm>
#include <cerrno>
#include <iostream>
using namespace oslab;
static Bytes bytes(size_t n,unsigned seed) {Bytes b(n);for(size_t i=0;i<n;++i)b[i]=(i*71+i/511+seed)%256;return b;}
int main(int argc,char** argv){try{
    if(argc<3)throw Error(EINVAL,"fs_driver MODE IMAGE [CACHE]");
    std::string mode=argv[1],path=argv[2];size_t cache=argc>3?std::stoul(argv[3]):0;
    FileSystem fs(path,2,cache);
    if(mode=="init") {fs.put("/keeper",bytes(8201,3));fs.put("/target",bytes(12305,7));}
    else if(mode=="overwrite")fs.put("/target",bytes(24607,11));
    else if(mode=="create")fs.put("/created",bytes(16407,17));
    else if(mode=="remove")fs.remove("/target");
    else if(mode=="mkdir")fs.mkdirs("/newdir");
    else if(mode=="batch")fs.put_many({{"/target",bytes(24607,11)},{"/created",bytes(16407,17)}});
    else if(mode=="fullremove")fs.remove("/keep");
    else if(mode=="legacyverify") {
        bool keeper=fs.read("/d/filler")==Bytes(309*BLOCK_SIZE,0x5a);
        std::cout<<"{\"keeper_ok\":"<<(keeper?"true":"false")<<",\"keep_exists\":"<<(fs.exists("/keep")?"true":"false")<<",\"free\":"<<fs.stats().free_blocks<<",\"inodes\":"<<fs.stats().used_inodes<<",\"fsck\":"<<fs.check().json()<<"}\n";return 0;
    }
    else if(mode=="empty"){}
    else if(mode=="pad") {
        if(argc<5)throw Error(EINVAL,"pad requires remaining block count");
        size_t wanted=std::stoul(argv[4]),free=fs.stats().free_blocks;
        if(free<=wanted+12)throw Error(EINVAL,"padding geometry");
        fs.put("/strict-padding",Bytes((free-wanted-1)*BLOCK_SIZE,0x3c));
        if(fs.stats().free_blocks!=wanted)throw Error(EINVAL,"padding did not reach requested free count");
    }
    else if(mode=="legacyfull") {
        if(fs.stats().free_blocks!=0 || !fs.check().ok)throw Error(EINVAL,"legacy fixture not full/valid");
        auto keep=fs.read("/d/filler");fs.remove("/keep");
        std::cout<<"{\"full_verified\":true,\"delete_success\":"<<(!fs.exists("/keep")&&keep==fs.read("/d/filler")?"true":"false")<<",\"free\":"<<fs.stats().free_blocks<<",\"fsck\":"<<fs.check().json()<<"}\n";return 0;
    }
    else if(mode=="reserve") {
        fs.mkdirs("/d");fs.put("/meta",Bytes(BLOCK_SIZE,1));auto f=fs.stats().free_blocks;
        fs.put("/d/fill",Bytes(size_t(f-METADATA_RESERVE-2)*BLOCK_SIZE,42));
        if(fs.stats().free_blocks!=METADATA_RESERVE)throw Error(EINVAL,"reserve fixture incorrect");
        auto denied=[&](const std::string& p,const Bytes& b,bool meta){try{if(meta)fs.put_metadata(p,b);else fs.put(p,b);}catch(const Error& e){return e.code==ENOSPC;}return false;};
        bool ordinary=denied("/ordinary",Bytes{1},false),new_meta=denied("/new-meta",Bytes{1},true),growth=denied("/meta",Bytes(2*BLOCK_SIZE,3),true);
        fs.put_metadata("/meta",Bytes(BLOCK_SIZE,2));bool metadata=fs.read("/meta")==Bytes(BLOCK_SIZE,2);
        fs.remove("/meta");
        std::cout<<"{\"ordinary_denied\":"<<(ordinary?"true":"false")<<",\"new_metadata_denied\":"<<(new_meta?"true":"false")<<",\"growth_denied\":"<<(growth?"true":"false")<<",\"metadata_ok\":"<<(metadata?"true":"false")<<",\"free\":"<<fs.stats().free_blocks<<",\"fsck\":"<<fs.check().json()<<"}\n";return 0;
    }
    else if(mode=="full") {
        fs.mkdirs("/d");fs.put("/keep",Bytes(100,1));auto f=fs.stats().free_blocks;
        if(f<14)throw Error(EINVAL,"full fixture geometry");
        fs.put("/d/filler",Bytes(size_t(f-2)*BLOCK_SIZE,0x5a));
        if(fs.stats().free_blocks!=0)throw Error(EINVAL,"fixture did not exhaust physical blocks");
        bool removed=false;int code=0;std::string error;
        try{fs.remove("/keep");removed=true;}catch(const Error& e){code=e.code;error=e.what();}
        std::cout<<"{\"full_verified\":true,\"delete_success\":"<<(removed?"true":"false")<<",\"error_code\":"<<code<<",\"error\":"<<json_quote(error)<<",\"free\":"<<fs.stats().free_blocks<<",\"fsck\":"<<fs.check().json()<<"}\n";return 0;
    } else if(mode=="rollback") {
        fs.put("/keep",bytes(600000,1));auto before=fs.stats();bool enospc=false;
        try{fs.put("/keep",bytes(900000,2));}catch(const Error& e){enospc=e.code==ENOSPC;}
        auto after=fs.stats();std::string xray=fs.xray();bool old_ok=fs.read("/keep")==bytes(600000,1);
        std::cout<<"{\"enospc\":"<<(enospc?"true":"false")<<",\"old_data_ok\":"<<(old_ok?"true":"false")<<",\"before_free\":"<<before.free_blocks<<",\"after_free\":"<<after.free_blocks<<",\"allocation_writes\":"<<(after.cache.writes-before.cache.writes)<<",\"fsck\":"<<fs.check().json()<<",\"xray\":"<<xray<<"}\n";return 0;
    } else if(mode=="verify"){
        bool keeper=fs.read("/keeper")==bytes(8201,3);std::string target="missing";
        if(fs.exists("/target")){auto b=fs.read("/target");target=b==bytes(12305,7)?"old":b==bytes(24607,11)?"new":"CORRUPT";}
        bool created=fs.exists("/created"),created_ok=!created||fs.read("/created")==bytes(16407,17);
        std::cout<<"{\"keeper_ok\":"<<(keeper?"true":"false")<<",\"target\":"<<json_quote(target)<<",\"created\":"<<(created?"true":"false")<<",\"created_ok\":"<<(created_ok?"true":"false")<<",\"newdir\":"<<(fs.exists("/newdir")?"true":"false")<<",\"free\":"<<fs.stats().free_blocks<<",\"inodes\":"<<fs.stats().used_inodes<<",\"fsck\":"<<fs.check().json()<<"}\n";return 0;
    } else throw Error(EINVAL,"unknown driver mode");
    std::cout<<"{\"ok\":true,\"free\":"<<fs.stats().free_blocks<<",\"fsck\":"<<fs.check().json()<<"}\n";return 0;
}catch(const Error& e){std::cout<<"{\"error\":"<<json_quote(e.what())<<",\"code\":"<<e.code<<"}\n";return 2;}catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 3;}}
