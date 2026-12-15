# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.6.0] - 2026-12-15

### Added
- `sonarr_season_picks` picks a release for every missing episode of a season from one Sonarr season search, which takes about 15 seconds, instead of one search per episode. It applies the same rule as `sonarr_episode_releases` to each episode (the smallest playable in-profile release among the newest 25, the newer one on a tie), and `min_size_gib` ignores smaller releases. Each row has the episode, how many releases were found and eligible, and the pick with its `guid` and `indexerId`. Season packs and releases that hold several episodes are not considered.
- `sonarr_grab_releases` downloads up to 25 picks in one call, each given as a `guid` and an `indexer_id`. One failing release, such as an expired search result, does not stop the rest. It never deletes a file.

### Changed
- Uvicorn's access log lines are written only for failed requests (HTTP 400 and up). A successful request repeated the tool call's own log line and showed only the Docker bridge address.

## [0.5.1] - 2026-12-15

### Changed
- `pick` in `radarr_movie_releases` and `sonarr_episode_releases` is now the smallest playable in-profile release among the newest 25, the newer one on a tie. It used to be the smallest in-profile release of any age, which could be an old copy or AV1. Releases whose name says AV1 or VVC are skipped, since many players can't play them; H.264 and HEVC/x265 (10-bit included) count as playable. `pick_from_newest` sets how many of the newest releases it looks at (default 25, at most 100), and `UNPLAYABLE_CODECS` in `formatting.py` sets which codecs it skips. With none playable in that window, there is no `pick` and a note says to look further back.

### Added
- Release rows carry `codec` (AV1, VVC, HEVC or H.264, read from the release name) and `playable`, and the result carries `pickRule`, the pick rule in words.

## [0.5.0] - 2026-12-15

### Added
- Movie rows carry Radarr's ratings: `rtScore` (Rotten Tomatoes, 0 to 100), `imdbRating` (0 to 10) and `metacriticScore` (0 to 100). They show in `radarr_largest_movies`, `radarr_list_movies`, `radarr_lookup_movie`, `radarr_cutoff_unmet`, `radarr_check_movies`, `mdblist_list_movies` (movies in the library) and the file rows of the replace and delete tools. A score is null when Radarr has none; Radarr can send 0 for an unrated movie, so 0 reads as no score.
- `radarr_largest_movies` takes `rt_below`, such as 50, to keep only movies with a Rotten Tomatoes score under that. Movies with no score are left out and counted in `noRtScore`.

## [0.4.2] - 2026-12-15

### Changed
- The `limit` argument of `radarr_movie_releases` and `sonarr_episode_releases` says to leave it unset unless the user named a number, so clients stop asking for just 3 to 6 releases. The default is still 25.

## [0.4.1] - 2026-12-15

### Changed
- The startup log line names the running version, such as `arr-mcp 0.4.0 transport=http …`.
- With Google sign-in, a token that Google has verified is trusted for 15 minutes, so a burst of requests makes the `tokeninfo` and `userinfo` calls once instead of on every request. A token revoked at Google keeps working for up to that long.

## [0.4.0] - 2026-12-15

### Added
- The server declares the project icon in its server info, as a 128 px PNG data URI, so clients that read MCP server icons can show it.
- `radarr_largest_movies` lists the largest movie files in the library, top 25 by default, with size, runtime, GiB per hour, quality, resolution, codec, release group, `movieId` and `movieFileId`. `min_size_gib` keeps only files at least that big.
- `radarr_movie_releases` lists the releases the indexers offer for one movie, newest first, or smallest first with `sort=size`. A release is `inProfile` when the movie's quality profile allows its quality and its custom format score meets the profile's minimum; by default only those are listed. Each row says whether it is smaller than the file on disk, and `pick` names the smallest in-profile release.
- `radarr_grab_release` downloads one release by `guid` and `indexerId`. With `replace_movie_file_id` it deletes that file once Radarr accepts the grab, so a smaller copy can import in its place, and keeps the file when Radarr says the release is for another movie.
- `radarr_delete_movie_file` deletes one movie file from disk by its `movieFileId`, leaving the movie in Radarr. `search_after` queues an automatic search for a new copy.

### Changed
- `sonarr_episode_releases` follows the same rule as `radarr_movie_releases`: rows come newest first by default (`sort=size` for smallest first, `sort=quality` for the old order), each row says whether the series' quality profile allows it (`inProfile`) and whether it is smaller than the file on disk, and `pick` names the smallest in-profile release. By default it lists releases that are both in the profile and under the large limit; `include_outside_profile` adds the rest.
- Server instructions ask clients to offer the `pick` release first when replacing a large file.

## [0.3.0] - 2026-12-15

### Changed
- Calls to Sonarr, Radarr and MDBList reuse one HTTP connection pool per service instead of opening a new connection for each request. The pools close when the server stops.
- Independent requests run together: status and health, disk space, the quality profile and root folder lookups when adding a title, an episode file and its episodes, and the library and exclusions reads in `radarr_check_movies` and `mdblist_list_movies`.
- The `write` log line for tools that change the server is now written by the tool call log from each tool's read-only annotation, before the arguments are checked, so a write call that fails validation is still logged.
- Requires fastmcp 4.2.9.
- README tools section is split into bullets, and `just logs` takes extra arguments.

## [0.2.0] - 2026-12-15

### Added
- `radarr_check_movies` checks up to 1000 IMDb or TMDb ids against the Radarr library in one call. Each row says have, wanted, unmonitored, excluded (on the import list exclusions) or notInLibrary, the summary counts them, and `missing_only` keeps the gaps. Titles of movies not in the library are looked up, up to 25 per call.
- `mdblist_find_lists` searches public MDBList lists by name (IMDb Top 250, Rotten Tomatoes, Metacritic and others) or lists the most liked ones. `mdblist_list_movies` reads a list in rank order and checks each movie against Radarr, with `missing_only` for the movies you don't have. Both need the new optional `MDBLIST_API_KEY`, and answer with setup steps when it isn't set.
- Every tool call is logged at info with the tool name, its arguments, how long it took, the caller, and `ok`, or at warning with the error.
- `radarr_history` and `sonarr_history` list what was imported from the download client on a day or in a window, newest first, with quality, size and import time.
- `sonarr_search_missing` queues a search for the aired, monitored episodes of one show that have no file. It takes a show name and refuses a name that matches no series or several.
- Server instructions ask clients to show lists of movies, series, episodes, queue or history items as a table.
- `radarr_disk_space` and `sonarr_disk_space` report free and total space per root folder and flag low space.
- `radarr_stuck_downloads` and `sonarr_stuck_downloads` list queue items with a warning, import error or failure. `radarr_blocklist_and_search` and `sonarr_blocklist_and_search` remove one such download from the queue and download client, blocklist its release and search again.
- `sonarr_series_detail` shows a show's seasons with episode and file counts and its missing episodes.
- `sonarr_episode_files` lists one show's episode files with size, runtime, GiB per hour, quality, resolution, codec and release group. `min_size_gib` keeps only files at least that big, `season_number` narrows to one season and `sort=size` puts the largest first. Each row has a `large` flag on the same 4 GiB per hour rule, and `large_only` keeps only those.
- `sonarr_large_episode_files` finds large episode files across the whole library, largest first. A file is large at 4 GiB per hour of runtime by default (4 GiB for an hour-long episode, 2 GiB for a 30-minute one); `gib_per_hour` changes the rate and `min_size_gib` uses one flat size instead. It skips shows whose total size could not hold a large file.
- `sonarr_delete_episode_file` deletes one episode file from disk by its `episodeFileId`, leaving the show and episode in Sonarr. `search_after` queues a search for the episode so Sonarr can grab a new copy. It is the first tool marked destructive.
- `sonarr_episode_releases` lists the releases the indexers offer for one episode, by `episode_file_id` or `episode_id`, with size, GiB per hour, quality, indexer and seeders. By default it keeps only releases under the large limit (4 GiB per hour of runtime, or a flat `max_size_gib`), best quality first, and leaves out season packs.
- `sonarr_grab_release` downloads one release by `guid` and `indexerId`. With `replace_episode_file_id` it deletes that file once Sonarr accepts the grab, so a smaller copy can import in its place, and keeps the file when Sonarr says the release is for other episodes.
- List results open with a `#` column that numbers the rows, continuing the count on later pages, so a row can be named by number.
- `sonarr_list_series` takes `sort=size` to rank shows by space on disk, and each series row has `averageEpisodeGiB`.
- `radarr_set_monitored` and `sonarr_set_monitored` turn monitoring on or off for a movie, a series or one season.
- `radarr_cutoff_unmet` and `sonarr_cutoff_unmet` list titles with a file below the quality profile's cutoff.
- `SONARR_DEFAULT_QUALITY_PROFILE`, `SONARR_DEFAULT_ROOT_FOLDER`, `RADARR_DEFAULT_QUALITY_PROFILE` and `RADARR_DEFAULT_ROOT_FOLDER` set what an add uses when the call names no profile or folder.
- `radarr_add_movie` accepts `imdb_id` as well as `tmdb_id`, and a `minimum_availability` (default `released`).
- `radarr_lookup_movie` reads a bare `tt…` term as an IMDb id.
- MIT license, contributing guide, and security policy.
- Limitations section in the README.

### Changed
- The container image is published only when a version is tagged (`v1.2.3`), after lint and tests pass, and each version gets a GitHub release with its changelog notes. Pushes to `main` no longer publish an image.
- GitHub Actions pinned to commit SHAs.
- List results (movies, series, episodes, lookups, queue, history, missing, calendar, cutoff, stuck downloads, seasons, quality profiles, root folders, disk space) give every row the same keys, with `null` for an empty field, so a client can lay them out as a table.
- Rows lead with the title and the fields a person reads, and put ids and paths last.
- `sonarr_list_series` and `sonarr_series_detail` report the series size on disk as `sizeGiB`.
- The server instructions say which results to show as a table, which columns to lead with, and to leave ids, paths and overviews out unless needed.

### Fixed
- `radarr_add_movie` sends `minimumAvailability`. Radarr treated a missing value as TBA, so a new movie counted as available at once.
- `radarr_add_movie` reports `alreadyInLibrary` when the movie was added between the lookup and the add, instead of an error.

## [0.1.0] - 2026-12-10

### Added
- Sonarr and Radarr MCP tools: search, add, and browse media.
- Streamable HTTP transport with bearer-token auth.
- Optional GitHub or Google OAuth for browser sign-in.
- Docker image published to `ghcr.io/dmorand17/arr-mcp`.
