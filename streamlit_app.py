from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from scipy.stats import chisquare
from statsmodels.stats.proportion import confint_proportions_2indep, proportions_ztest

st.set_page_config(
    page_title="Subscription Product Analytics",
    page_icon="📈",
    layout="wide",
)

DATA_DIR = Path(__file__).resolve().parent / "data"


@st.cache_data
def load_tables():
    users = pd.read_csv(DATA_DIR / "users.csv", parse_dates=["signup_date"])
    subs = pd.read_csv(
        DATA_DIR / "subscriptions.csv",
        parse_dates=["trial_start_date", "paid_start_date", "end_date"],
    )
    exp = pd.read_csv(DATA_DIR / "experiment_dataset.csv", parse_dates=["signup_date"])
    cohort = pd.read_csv(DATA_DIR / "cohort_retention.csv")
    users["country"] = users["country"].fillna("Unknown")
    exp["country"] = exp["country"].fillna("Unknown")
    return users, subs, exp, cohort


users, subs, exp, cohort = load_tables()

st.title("Subscription Product Analytics: Funnel, Retention & A/B Experimentation")
st.caption(
    "End-to-end SaaS analytics across 40,000 users, 26,894 trial subscriptions, and the paywall_onboarding_v1 A/B test."
)

# Sidebar filters
st.sidebar.header("Segment Filters")
channels = sorted(users["acquisition_channel"].unique())
devices = sorted(users["device"].unique())
countries = sorted(users["country"].unique())

sel_channels = st.sidebar.multiselect("Acquisition Channel", channels, default=channels)
sel_devices = st.sidebar.multiselect("Device", devices, default=devices)
sel_countries = st.sidebar.multiselect("Country", countries, default=countries)

u_filt = users[
    users["acquisition_channel"].isin(sel_channels)
    & users["device"].isin(sel_devices)
    & users["country"].isin(sel_countries)
]
exp_filt = exp[
    exp["acquisition_channel"].isin(sel_channels)
    & exp["device"].isin(sel_devices)
    & exp["country"].isin(sel_countries)
]
user_sub = u_filt.merge(subs, on="user_id", how="left")

if u_filt.empty:
    st.warning("No users match the selected filters.")
    st.stop()

total_users = u_filt["user_id"].nunique()
trial_users = user_sub.loc[user_sub["trial_start_date"].notna(), "user_id"].nunique()
paid_users = user_sub.loc[user_sub["paid_start_date"].notna(), "user_id"].nunique()
retained_users = user_sub.loc[user_sub["status"] == "active", "user_id"].nunique()
signup_to_paid = (paid_users / total_users * 100) if total_users else 0.0
trial_to_paid = (paid_users / trial_users * 100) if trial_users else 0.0

k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Total Signups", f"{total_users:,}")
k2.metric("Trial Starters", f"{trial_users:,}")
k3.metric("Paying Customers", f"{paid_users:,}")
k4.metric("Signup → Paid Conv.", f"{signup_to_paid:.2f}%")
k5.metric("Trial → Paid Conv.", f"{trial_to_paid:.2f}%")

tab1, tab2, tab3, tab4 = st.tabs(
    [
        "1. Executive Overview & Funnel",
        "2. Retention & Churn",
        "3. A/B Experiment Validation",
        "4. Recommendations & Methodology",
    ]
)

with tab1:
    c1, c2 = st.columns(2)
    with c1:
        funnel_df = pd.DataFrame(
            {
                "Stage": ["Signup", "Trial", "Paid", "Retained"],
                "Users": [total_users, trial_users, paid_users, retained_users],
            }
        )
        fig = go.Figure(
            go.Funnel(
                y=funnel_df["Stage"],
                x=funnel_df["Users"],
                textinfo="value+percent initial+percent previous",
            )
        )
        fig.update_layout(title="Subscription Conversion Funnel")
        st.plotly_chart(fig, use_container_width=True)

    with c2:
        monthly_signups = (
            u_filt.assign(signup_month=u_filt["signup_date"].dt.to_period("M").astype(str))
            .groupby("signup_month", as_index=False)["user_id"]
            .nunique()
            .rename(columns={"user_id": "Signups"})
        )
        fig = px.line(
            monthly_signups,
            x="signup_month",
            y="Signups",
            markers=True,
            title="Monthly User Signups",
        )
        st.plotly_chart(fig, use_container_width=True)

    c3, c4 = st.columns(2)
    with c3:
        ch_conv = (
            user_sub.assign(is_paid=user_sub["paid_start_date"].notna().astype(int))
            .groupby("acquisition_channel", as_index=False)
            .agg(users=("user_id", "nunique"), paid=("is_paid", "sum"))
        )
        ch_conv["conversion_pct"] = ch_conv["paid"] / ch_conv["users"] * 100
        ch_conv = ch_conv.sort_values("conversion_pct", ascending=False)
        fig = px.bar(
            ch_conv,
            x="acquisition_channel",
            y="conversion_pct",
            text=ch_conv["conversion_pct"].round(1),
            title="Signup → Paid Conversion by Acquisition Channel (%)",
            labels={"acquisition_channel": "Channel", "conversion_pct": "Conversion (%)"},
        )
        fig.update_traces(texttemplate="%{text:.1f}%", textposition="outside")
        st.plotly_chart(fig, use_container_width=True)

    with c4:
        dev_conv = (
            user_sub.assign(is_paid=user_sub["paid_start_date"].notna().astype(int))
            .groupby("device", as_index=False)
            .agg(users=("user_id", "nunique"), paid=("is_paid", "sum"))
        )
        dev_conv["conversion_pct"] = dev_conv["paid"] / dev_conv["users"] * 100
        fig = px.bar(
            dev_conv,
            x="device",
            y="conversion_pct",
            color="device",
            text=dev_conv["conversion_pct"].round(1),
            title="Signup → Paid Conversion by Device (%)",
            labels={"device": "Device", "conversion_pct": "Conversion (%)"},
        )
        fig.update_traces(texttemplate="%{text:.1f}%", textposition="outside")
        st.plotly_chart(fig, use_container_width=True)

with tab2:
    paying = user_sub[user_sub["status"].isin(["active", "churned"])].copy()
    churned = paying[paying["status"] == "churned"]
    active = paying[paying["status"] == "active"]
    churn_rate = (len(churned) / len(paying) * 100) if len(paying) else 0.0
    lost_mrr = churned["monthly_price"].sum()
    active_mrr = active["monthly_price"].sum()

    r1, r2, r3, r4 = st.columns(4)
    r1.metric("Paying Subscribers", f"{len(paying):,}")
    r2.metric("Churn Rate", f"{churn_rate:.2f}%")
    r3.metric("Lost MRR", f"${lost_mrr:,.0f}")
    r4.metric("Active MRR", f"${active_mrr:,.0f}")

    c1, c2 = st.columns([1.4, 1.0])
    with c1:
        pivot_ret = cohort.pivot(
            index="cohort_month", columns="month_number", values="retention_rate"
        )
        # Handle rates stored either as 0-1 or 0-100
        if pivot_ret.max().max() <= 1.0:
            pivot_ret = pivot_ret * 100
        fig = px.imshow(
            pivot_ret.round(1),
            text_auto=".1f",
            aspect="auto",
            color_continuous_scale="Blues",
            title="Monthly Cohort Retention Heatmap (%)",
            labels={"x": "Months Since Paid Conversion", "y": "Cohort Month", "color": "Retention %"},
        )
        st.plotly_chart(fig, use_container_width=True)

    with c2:
        plan_churn = (
            paying.assign(is_churn=(paying["status"] == "churned").astype(int))
            .groupby("plan", as_index=False)
            .agg(paying_users=("user_id", "count"), churned=("is_churn", "sum"))
        )
        plan_churn["churn_rate_pct"] = plan_churn["churned"] / plan_churn["paying_users"] * 100
        fig = px.bar(
            plan_churn,
            x="plan",
            y="churn_rate_pct",
            color="plan",
            text=plan_churn["churn_rate_pct"].round(2),
            title="Churn Rate by Subscription Plan (%)",
            labels={"plan": "Plan", "churn_rate_pct": "Churn Rate (%)"},
        )
        fig.update_traces(texttemplate="%{text:.2f}%", textposition="outside")
        st.plotly_chart(fig, use_container_width=True)

with tab3:
    summary = (
        exp_filt.groupby("variant")
        .agg(
            users=("user_id", "count"),
            conversions=("converted", "sum"),
            retained=("retained", "sum"),
            total_revenue=("revenue", "sum"),
            arpu=("revenue", "mean"),
        )
        .reindex(["A", "B"])
    )
    summary["conversion_rate"] = summary["conversions"] / summary["users"]
    summary["retention_rate"] = summary["retained"] / summary["users"]

    if summary["users"].isna().any() or (summary["users"] == 0).any():
        st.warning("Both Variant A and Variant B require users in the filtered segment.")
    else:
        u_arr = summary["users"].to_numpy()
        c_arr = summary["conversions"].to_numpy()
        cr_a, cr_b = summary["conversion_rate"].iloc[0], summary["conversion_rate"].iloc[1]
        abs_lift = cr_b - cr_a
        rel_lift = (abs_lift / cr_a) * 100 if cr_a else 0.0

        _, srm_p = chisquare(f_obs=u_arr, f_exp=[u_arr.sum() / 2, u_arr.sum() / 2])
        z_stat, p_val = proportions_ztest(count=c_arr, nobs=u_arr)
        ci_low, ci_high = confint_proportions_2indep(
            count1=c_arr[0], nobs1=u_arr[0], count2=c_arr[1], nobs2=u_arr[1], method="wald"
        )
        # Note: confint_proportions_2indep computes p1 - p2 (A - B), flip for B - A
        ci_b_minus_a = (-ci_high * 100, -ci_low * 100)

        a1, a2, a3, a4, a5 = st.columns(5)
        a1.metric("Variant A Conv.", f"{cr_a:.2%}")
        a2.metric("Variant B Conv.", f"{cr_b:.2%}", delta=f"{abs_lift:+.2%}")
        a3.metric("Relative Lift", f"{rel_lift:+.1f}%")
        a4.metric("Z-Test p-value", f"{p_val:.2e}")
        a5.metric("SRM Check (p)", f"{srm_p:.3f} ({'PASS' if srm_p >= 0.001 else 'FAIL'})")

        st.info(
            f"95% Confidence Interval for Absolute Lift (Variant B − A): "
            f"[{ci_b_minus_a[0]:+.2f} pp, {ci_b_minus_a[1]:+.2f} pp] | "
            f"ARPU Guardrail: Variant A ${summary['arpu'].iloc[0]:.2f} → Variant B ${summary['arpu'].iloc[1]:.2f}"
        )

        c1, c2 = st.columns(2)
        with c1:
            dev_ab = (
                exp_filt.groupby(["device", "variant"], as_index=False)
                .agg(users=("user_id", "count"), conv=("converted", "sum"))
            )
            dev_ab["rate_pct"] = dev_ab["conv"] / dev_ab["users"] * 100
            fig = px.bar(
                dev_ab,
                x="device",
                y="rate_pct",
                color="variant",
                barmode="group",
                text=dev_ab["rate_pct"].round(1),
                title="Experiment Conversion Rate by Device (%)",
                labels={"rate_pct": "Conversion Rate (%)", "device": "Device"},
            )
            fig.update_traces(texttemplate="%{text:.1f}%", textposition="outside")
            st.plotly_chart(fig, use_container_width=True)

        with c2:
            arpu_df = summary.reset_index()[["variant", "arpu", "retention_rate"]].copy()
            arpu_df["retention_pct"] = arpu_df["retention_rate"] * 100
            fig = px.bar(
                arpu_df,
                x="variant",
                y="arpu",
                color="variant",
                text=arpu_df["arpu"].round(2),
                title="Guardrail Metric: Revenue per User (ARPU) by Variant",
                labels={"variant": "Variant", "arpu": "ARPU ($)"},
            )
            fig.update_traces(texttemplate="$%{text:.2f}", textposition="outside")
            st.plotly_chart(fig, use_container_width=True)

with tab4:
    st.subheader("Prioritized Business Recommendations")
    st.markdown(
        """
        1. **Roll Out Variant B to 100% of Users:** Variant B improved paid conversion from **17.4% to 20.2%** (+2.9 pp, p < 0.001) while lifting ARPU from **$10.73 to $13.07** with zero retention regression.
        2. **Reallocate Acquisition Spend:** Referral (~22.8%) and Organic (~22.2%) convert significantly higher than Paid Search (~15%); shift budget toward referral incentives and organic growth.
        3. **Target Trial-to-Paid Activation:** The steepest drop-off (~19,000 non-converting trial users) occurs between trial start and paid conversion—prioritize early onboarding activation in the first 7 days.
        4. **Improve First-Month Engagement Over Pricing Changes:** Churn (~37%, ~$43K lost MRR) is nearly identical across Standard and Pro plans, indicating product activation drives retention more than price tiering.
        """
    )
