/** @odoo-module **/

/**
 * Adds Enterprise-style fuzzy search to the Community-to-Enterprise Lite
 * home menu (replacing the dummy focus input the Lite theme ships) and
 * patches the app grid so it is filtered live while typing.
 */

import { HomeMenu } from "@community_enterprise_theme_lite_pr/home_menu/home_menu";
import { patch } from "@web/core/utils/patch";
import { useState } from "@odoo/owl";

const MAX_MENU_RESULTS = 12;

/**
 * Rank a label against a query using a subsequence (fuzzy) match.
 * Returns -1 when the query is not a match, otherwise a score where a
 * higher value means a better match.
 *
 * @param {string} label
 * @param {string} query
 * @returns {number}
 */
export function fuzzyScore(label, query) {
    const haystack = (label || "").toLowerCase();
    const needle = (query || "").toLowerCase().trim();
    if (!needle) {
        return 0;
    }

    let score = 0;
    const direct = haystack.indexOf(needle);
    if (direct === 0) {
        score += 120;
    } else if (direct > 0) {
        score += 80;
    }

    let hIndex = 0;
    let streak = 0;
    for (const char of needle) {
        if (char === " ") {
            streak = 0;
            continue;
        }
        const found = haystack.indexOf(char, hIndex);
        if (found === -1) {
            return -1;
        }
        score += 10;
        if (found === hIndex) {
            streak += 1;
            score += streak * 4;
        } else {
            streak = 0;
            score -= Math.min(found - hIndex, 6);
        }
        const previous = haystack[found - 1];
        if (
            found === 0 ||
            previous === " " ||
            previous === "-" ||
            previous === "/" ||
            previous === "_"
        ) {
            score += 12;
        }
        hIndex = found + 1;
    }

    // Prefer shorter labels when scores are close (fewer garbage characters).
    return score - haystack.length * 0.15;
}

patch(HomeMenu.prototype, {
    setup() {
        super.setup(...arguments);
        this.searchState = useState({ query: "", activeIndex: -1 });
    },

    /** App grid, fuzzy-filtered and ranked when a query is active. */
    get displayedApps() {
        const apps = super.displayedApps;
        const query = this.searchQuery;
        if (!query) {
            return apps;
        }
        return apps
            .map((app) => ({ app, score: fuzzyScore(app.label, query) }))
            .filter(({ score }) => score >= 0)
            .sort((a, b) => b.score - a.score)
            .map(({ app }) => app);
    },

    get searchQuery() {
        return this.searchState.query.trim();
    },

    /** Park Group branded background (dimmed so the app grid stays legible). */
    get backgroundImageStyle() {
        const url = "/sgc_home_menu_search/static/img/background-park-architecture.jpg";
        return (
            `background-image: linear-gradient(rgba(7, 12, 24, 0.5), rgba(7, 12, 24, 0.5)), ` +
            `url("${url}") !important; ` +
            `background-size: cover !important; ` +
            `background-position: center !important; ` +
            `background-repeat: no-repeat !important;`
        );
    },

    /** Menus (not apps) matching the query, best matches first. */
    get searchMenuItems() {
        const query = this.searchQuery;
        if (!query) {
            return [];
        }
        const { menuItems } = this.appsAndMenuItems;
        return menuItems
            .map((item) => ({ item, score: fuzzyScore(item.label, query) }))
            .filter(({ score }) => score >= 0)
            .sort((a, b) => b.score - a.score)
            .slice(0, MAX_MENU_RESULTS)
            .map(({ item }) => item);
    },

    onSearchInput() {
        this.searchState.activeIndex = -1;
    },

    onSearchKeydown(ev) {
        const results = this.searchMenuItems;
        switch (ev.key) {
            case "ArrowDown":
                if (results.length) {
                    ev.preventDefault();
                    this.searchState.activeIndex =
                        (this.searchState.activeIndex + 1) % results.length;
                    this._scrollActiveResultIntoView();
                }
                break;
            case "ArrowUp":
                if (results.length) {
                    ev.preventDefault();
                    this.searchState.activeIndex =
                        (this.searchState.activeIndex <= 0
                            ? results.length
                            : this.searchState.activeIndex) - 1;
                    this._scrollActiveResultIntoView();
                }
                break;
            case "Enter": {
                if (!this.searchQuery) {
                    return;
                }
                ev.preventDefault();
                const active = results[this.searchState.activeIndex];
                if (active) {
                    this.openMenuItem(active);
                } else if (results.length) {
                    this.openMenuItem(results[0]);
                } else if (this.displayedApps.length) {
                    this.onAppClicked(this.displayedApps[0]);
                }
                break;
            }
            case "Escape":
                if (this.searchQuery) {
                    ev.preventDefault();
                    this.clearSearch();
                }
                break;
        }
    },

    _scrollActiveResultIntoView() {
        setTimeout(() => {
            const container = this.searchInputRef.el?.parentElement;
            const active = container?.querySelector(".o_home_menu_search_result_active");
            if (active) {
                active.scrollIntoView({ block: "nearest" });
            }
        }, 0);
    },

    openMenuItem(item) {
        const menu = this.menuService.getMenu(item.id);
        if (menu) {
            this.menuService.selectMenu(menu);
        }
    },

    clearSearch() {
        this.searchState.query = "";
        this.searchState.activeIndex = -1;
        this._focusInput();
    },
});
