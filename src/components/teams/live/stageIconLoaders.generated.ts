/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The icons the scenes draw, by their `@datalayer/icons-react` export name:
 * every cast member's `persona.icon` and every prop's `icon`, each its own
 * module, imported the first time it is drawn. The icons not exported yet
 * (`PENDING_ICONS` of `scripts/codegen/icons_react.py`) are left out.
 *
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 *
 * @module components/teams/live/stageIconLoaders.generated
 */

import type { ComponentType, SVGProps } from 'react';

/** What an icons-react icon takes. */
export type StageIconComponent = ComponentType<
  SVGProps<SVGSVGElement> & {
    size?: number;
    colored?: boolean;
    title?: string;
  }
>;

/** Every icon a scene draws, each its own module. */
export const STAGE_ICON_LOADERS: Readonly<
  Record<string, () => Promise<{ default: StageIconComponent }>>
> = {
  AbacusIcon: () => import('@datalayer/icons-react/data2/AbacusIcon'),
  AwsAmazonApiGatewayIcon: () => import('@datalayer/icons-react/aws/AwsAmazonApiGatewayIcon'),
  AwsAmazonEc2Icon: () => import('@datalayer/icons-react/aws/AwsAmazonEc2Icon'),
  AwsAmazonRdsIcon: () => import('@datalayer/icons-react/aws/AwsAmazonRdsIcon'),
  AwsAmazonSimpleStorageServiceIcon: () => import('@datalayer/icons-react/aws/AwsAmazonSimpleStorageServiceIcon'),
  AwsAwsCloudtrailIcon: () => import('@datalayer/icons-react/aws/AwsAwsCloudtrailIcon'),
  AwsAwsCostExplorerIcon: () => import('@datalayer/icons-react/aws/AwsAwsCostExplorerIcon'),
  AwsAwsIdentityAndAccessManagementIcon: () => import('@datalayer/icons-react/aws/AwsAwsIdentityAndAccessManagementIcon'),
  AwsAwsLambdaIcon: () => import('@datalayer/icons-react/aws/AwsAwsLambdaIcon'),
  BankIcon: () => import('@datalayer/icons-react/data2/BankIcon'),
  BooksIcon: () => import('@datalayer/icons-react/data2/BooksIcon'),
  BriefcaseIcon: () => import('@datalayer/icons-react/data2/BriefcaseIcon'),
  BullseyeIcon: () => import('@datalayer/icons-react/data2/BullseyeIcon'),
  ChartDecreasingIcon: () => import('@datalayer/icons-react/data2/ChartDecreasingIcon'),
  ChartIncreasingIcon: () => import('@datalayer/icons-react/data2/ChartIncreasingIcon'),
  CloudIcon: () => import('@datalayer/icons-react/data1/CloudIcon'),
  CloudUploadIcon: () => import('@datalayer/icons-react/data1/CloudUploadIcon'),
  CompassIcon: () => import('@datalayer/icons-react/data2/CompassIcon'),
  ControlKnobsIcon: () => import('@datalayer/icons-react/data2/ControlKnobsIcon'),
  CreditCardIcon: () => import('@datalayer/icons-react/data2/CreditCardIcon'),
  DatabaseIcon: () => import('@datalayer/icons-react/data1/DatabaseIcon'),
  DatasetIcon: () => import('@datalayer/icons-react/data1/DatasetIcon'),
  DepartmentStoreIcon: () => import('@datalayer/icons-react/data2/DepartmentStoreIcon'),
  DollardBankNoteIcon: () => import('@datalayer/icons-react/data2/DollardBankNoteIcon'),
  EyeIcon: () => import('@datalayer/icons-react/data2/EyeIcon'),
  FireIcon: () => import('@datalayer/icons-react/data2/FireIcon'),
  KeyIcon: () => import('@datalayer/icons-react/data2/KeyIcon'),
  LedgerIcon: () => import('@datalayer/icons-react/data2/LedgerIcon'),
  MegaphoneIcon: () => import('@datalayer/icons-react/data2/MegaphoneIcon'),
  PackageIcon: () => import('@datalayer/icons-react/data2/PackageIcon'),
  PirateFlagIcon: () => import('@datalayer/icons-react/data2/PirateFlagIcon'),
  PoliceCarLightIcon: () => import('@datalayer/icons-react/data2/PoliceCarLightIcon'),
  RadarIcon: () => import('@datalayer/icons-react/data1/RadarIcon'),
  ScientistIcon: () => import('@datalayer/icons-react/data2/ScientistIcon'),
  ScrollIcon: () => import('@datalayer/icons-react/data2/ScrollIcon'),
  ShieldIcon: () => import('@datalayer/icons-react/data2/ShieldIcon'),
  ToolboxIcon: () => import('@datalayer/icons-react/data2/ToolboxIcon'),
  UnlockedIcon: () => import('@datalayer/icons-react/data2/UnlockedIcon'),
  WomanTechnologistIcon: () => import('@datalayer/icons-react/data2/WomanTechnologistIcon'),
  WrappedGiftIcon: () => import('@datalayer/icons-react/data2/WrappedGiftIcon'),
};
