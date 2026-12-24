cmake_minimum_required(VERSION 3.22.1)
project("toolgram_exterahook")

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(lsplant REQUIRED CONFIG)
find_package(shadowhook REQUIRED CONFIG)
find_package(exterahook REQUIRED CONFIG)

add_library(exterahook SHARED exterahook_host.cpp)
target_link_libraries(exterahook
        exterahook::exterahook
        lsplant::lsplant
        lsplant::dex_builder_static
        shadowhook::shadowhook
        log
        z)
target_link_options(exterahook PRIVATE -Wl,-z,max-page-size=16384)
