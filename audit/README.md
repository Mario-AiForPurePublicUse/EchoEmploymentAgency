# IT Governance and Audit

> **Status:** Preliminary / under design  \|  **As of:** November 20, 2026  \|  **Document type:** Living document — this file will change as we learn, test, and design the project.

This directory defines a **preliminary, human-reviewed control process** inspired by IT general controls (ITGCs). I

## Preliminary Excel workbook

`Echo_IT_Governance_Registers_2026-11-20.xlsx` contains empty, structured registers for hardware, systems, applications, access, privileged accounts, SOD, changes, incidents, controls, tests, evidence, findings and the audit calendar.

## Control areas

1. Access provisioning/modification/termination, MFA, privileged access and periodic review.  
2. Change requests, approval, testing, deployment and rollback records.  
3. Operations: incidents, backups, monitoring and recovery testing.  
4. Development: reviewed code, testing evidence, release control and environment separation.

## Evidence and human review

An agent may help prepare a workpaper, but **a designated human completes control testing and records the conclusion**. Store confidential evidence in approved access-controlled locations and reference it in the workbook; do not push evidence files or passwords into Git.

## Immediate priority

Begin with an accurate systems inventory and a simple change register. Expand the control catalog after the actual platforms, risks and owners have been verified.