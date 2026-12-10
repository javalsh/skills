package com.cursor.keepbusy;

import java.util.List;

/**
 * 保活需求摘要（只读）。
 *
 * @author shaohua.liu
 * Create at 2026/8/25
 */
public final class RequirementBrief {

    private final String goal;

    private final List<String> constraints;

    private final String selectedApproach;

    /**
     * @param goal              目标说明
     * @param constraints       硬约束列表
     * @param selectedApproach  选定方案
     */
    public RequirementBrief(String goal, List<String> constraints, String selectedApproach) {
        this.goal = goal;
        this.constraints = List.copyOf(constraints);
        this.selectedApproach = selectedApproach;
    }

    public String getGoal() {
        return goal;
    }

    public List<String> getConstraints() {
        return constraints;
    }

    public String getSelectedApproach() {
        return selectedApproach;
    }
}
